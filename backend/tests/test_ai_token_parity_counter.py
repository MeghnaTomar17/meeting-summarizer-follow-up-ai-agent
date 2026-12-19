"""Exact token counting, runtime verification and the Ollama budget gate.

The synthetic tokenizer below has llama-bpe structure (byte-level alphabet,
merges, control tokens) so behaviour is tested without the 128k-token model
vocabulary. Parity with the real ``llama3.2:3b`` vocabulary is covered by the
opt-in test at the end (MANNERAI_LLAMA_TOKENIZER_PARITY_DIR).
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import httpx

BACKEND_ROOT = Path(__file__).resolve().parents[1]
AI_SERVICE_ROOT = BACKEND_ROOT / "ai-service"
SERVICE_NAMES = ("gateway-service", "meeting-service", "ai-service", "search-service", "worker-service")
MODEL = "llama3.2:3b"
DIGEST = "a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72"
VERSION = "0.40.12"


def _prepare_ai_imports() -> None:
    for module_name in list(sys.modules):
        if any(
            module_name == package or module_name.startswith(f"{package}.")
            for package in ("app", "agents", "llm", "pipelines")
        ):
            del sys.modules[module_name]
    for service_name in SERVICE_NAMES:
        service_root = str(BACKEND_ROOT / service_name)
        while service_root in sys.path:
            sys.path.remove(service_root)
    if str(BACKEND_ROOT) not in sys.path:
        sys.path.insert(0, str(BACKEND_ROOT))
    sys.path.insert(0, str(AI_SERVICE_ROOT))


def _byte_alphabet() -> list[str]:
    """GPT-2 byte-to-unicode table, as used by llama-bpe vocabularies."""
    printable = (
        list(range(ord("!"), ord("~") + 1))
        + list(range(ord("¡"), ord("¬") + 1))
        + list(range(ord("®"), ord("ÿ") + 1))
    )
    codes = printable[:]
    extra = 0
    for byte in range(256):
        if byte not in printable:
            printable.append(byte)
            codes.append(256 + extra)
            extra += 1
    return [chr(code) for code in codes]


SPECIALS = ["<|begin_of_text|>", "<|start_header_id|>", "<|end_header_id|>", "<|eot_id|>"]


def synthetic_model_info(*, pre: str = "llama-bpe") -> dict:
    tokens = _byte_alphabet()
    merges = ["h e", "l l", "he ll", "hell o", "Ġ w", "o r", "Ġw or", "Ġwor l", "Ġworl d"]
    for merge in merges:
        tokens.append(merge.replace(" ", ""))
    token_types = [1] * len(tokens)
    bos = len(tokens)
    tokens.extend(SPECIALS)
    token_types.extend([3] * len(SPECIALS))
    return {
        "general.architecture": "llama",
        "llama.context_length": 131072,
        "tokenizer.ggml.model": "gpt2",
        "tokenizer.ggml.pre": pre,
        "tokenizer.ggml.tokens": tokens,
        "tokenizer.ggml.token_type": token_types,
        "tokenizer.ggml.merges": merges,
        "tokenizer.ggml.bos_token_id": bos,
    }


class LlamaBpeTokenizerTests(unittest.TestCase):
    def setUp(self) -> None:
        _prepare_ai_imports()
        self.module = importlib.import_module("llm.llama_bpe_tokenizer")
        self.info = synthetic_model_info()
        self.tokenizer = self.module.LlamaBpeTokenizer(
            self.module.GgufTokenizerSpec.from_model_info(self.info)
        )
        self.vocab = {token: index for index, token in enumerate(self.info["tokenizer.ggml.tokens"])}

    def test_bpe_merges_specials_and_bos(self) -> None:
        bos = self.info["tokenizer.ggml.bos_token_id"]
        ids = self.tokenizer.encode("<|start_header_id|>hello world<|eot_id|>")
        self.assertEqual(
            ids,
            [
                bos,
                self.vocab["<|start_header_id|>"],
                self.vocab["hello"],
                self.vocab["Ġworld"],
                self.vocab["<|eot_id|>"],
            ],
        )

    def test_bos_is_added_even_when_text_starts_with_bos(self) -> None:
        bos = self.info["tokenizer.ggml.bos_token_id"]
        self.assertEqual(self.tokenizer.encode("<|begin_of_text|>")[:2], [bos, bos])
        self.assertEqual(self.tokenizer.encode(""), [bos])

    def test_every_byte_sequence_is_countable(self) -> None:
        text = "naïve 東京 😀\t\r\n  'll"
        self.assertEqual(self.tokenizer.count(text), len(self.tokenizer.encode(text)))
        self.assertGreater(self.tokenizer.count(text), len(text.encode()) // 4)

    def test_only_llama_bpe_gguf_tokenizers_are_accepted(self) -> None:
        for info in (synthetic_model_info(pre="qwen2"), {**synthetic_model_info(), "tokenizer.ggml.model": "llama"}):
            spec = self.module.GgufTokenizerSpec.from_model_info(info)
            with self.assertRaises(self.module.UnsupportedTokenizerError):
                self.module.LlamaBpeTokenizer(spec)
        broken = synthetic_model_info()
        del broken["tokenizer.ggml.merges"]
        with self.assertRaises(self.module.UnsupportedTokenizerError):
            self.module.GgufTokenizerSpec.from_model_info(broken)

    def test_fingerprint_changes_with_vocabulary(self) -> None:
        other = synthetic_model_info()
        other["tokenizer.ggml.merges"] = other["tokenizer.ggml.merges"][:-1]
        other_spec = self.module.GgufTokenizerSpec.from_model_info(other)
        self.assertNotEqual(other_spec.fingerprint(), self.tokenizer.fingerprint)
        self.assertTrue(self.tokenizer.fingerprint.startswith("sha256:"))


class FakeOllama:
    """In-process Ollama: identity, verbose show, debug render and chat."""

    def __init__(self, *, model_info: dict, rendered: str, prompt_eval_count: int | None = None):
        self.model_info = model_info
        self.rendered = rendered
        self.prompt_eval_count = prompt_eval_count
        self.done_reason = "stop"
        self.calls: list[tuple[str, dict | None]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.url.path, body))
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": VERSION})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"model_info": self.model_info})
        if request.url.path == "/api/chat" and body.get("_debug_render_only"):
            return httpx.Response(
                200,
                json={
                    "model": MODEL,
                    "done": False,
                    "message": {"role": "", "content": ""},
                    "_debug_info": {"rendered_template": self.rendered},
                },
            )
        if request.url.path == "/api/chat":
            payload = {
                "model": MODEL,
                "done": True,
                "done_reason": self.done_reason,
                "message": {"role": "assistant", "content": '{"content": "ok", "key_topics": []}'},
            }
            if self.prompt_eval_count is not None:
                payload["prompt_eval_count"] = self.prompt_eval_count
            return httpx.Response(200, json=payload)
        return httpx.Response(404)

    @property
    def generation_calls(self) -> list[dict]:
        return [body for path, body in self.calls if path == "/api/chat" and not body.get("_debug_render_only")]


class OllamaVerifiedBudgetTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        _prepare_ai_imports()
        self.contracts = importlib.import_module("app.contracts")
        self.errors = importlib.import_module("llm.errors")
        self.runtime_module = importlib.import_module("llm.ollama_runtime")
        self.client_module = importlib.import_module("llm.ollama_client")
        self.tokenizer_module = importlib.import_module("llm.llama_bpe_tokenizer")
        self.runtime_module._TOKENIZER_CACHE.clear()
        self.info = synthetic_model_info()
        self.tokenizer = self.tokenizer_module.LlamaBpeTokenizer(
            self.tokenizer_module.GgufTokenizerSpec.from_model_info(self.info)
        )
        self.rendered = "<|start_header_id|>system<|end_header_id|>\n\nhello world<|eot_id|>"
        self.tempdir = tempfile.TemporaryDirectory()
        self.evidence_path = Path(self.tempdir.name) / "parity.json"
        self.request = self.contracts.ModelRequest(
            instructions="Summarize.",
            input_text="hello world",
            response_schema={"title": "SummaryAgentOutput", "type": "object"},
            budget_scope="summary",
        )

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def _identity(self, **overrides):
        values = dict(
            ollama_version=VERSION,
            model=MODEL,
            model_digest=DIGEST,
            tokenizer_fingerprint=self.tokenizer.fingerprint,
            architecture_context_tokens=131072,
        )
        values.update(overrides)
        return self.runtime_module.OllamaRuntimeIdentity(**values)

    def _write_evidence(self, identity=None, *, counted=40, runtime=40) -> None:
        self.runtime_module.TokenParityEvidence.write(
            self.evidence_path,
            identity or self._identity(),
            [{"scope": "summary", "counted_tokens": counted, "runtime_prompt_eval_count": runtime}],
        )

    def _provider(self, fake: FakeOllama, *, context_tokens: int = 8192):
        client = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
        provider = self.client_module.OllamaModelProvider(
            base_url="http://ollama.test",
            model=MODEL,
            client=client,
            context_tokens=context_tokens,
            max_output_tokens=4096,
            safety_margin_tokens=256,
            token_parity_evidence_path=self.evidence_path,
        )
        return provider, client

    async def test_without_evidence_no_request_is_made(self) -> None:
        fake = FakeOllama(model_info=self.info, rendered=self.rendered)
        provider, client = self._provider(fake)
        with self.assertRaises(self.errors.ModelBudgetUnverifiedError):
            await provider.generate(self.request)
        self.assertEqual(fake.calls, [])
        await client.aclose()

    async def test_matching_evidence_counts_render_and_sends_explicit_limits(self) -> None:
        self._write_evidence()
        expected_tokens = self.tokenizer.count(self.rendered)
        fake = FakeOllama(model_info=self.info, rendered=self.rendered, prompt_eval_count=expected_tokens)
        provider, client = self._provider(fake)
        with self.assertNoLogs(level="ERROR"):
            response = await provider.generate(self.request)
        self.assertEqual(response.content, '{"content": "ok", "key_topics": []}')
        [generation] = fake.generation_calls
        self.assertEqual(generation["options"], {"num_ctx": 8192, "num_predict": 1536})
        self.assertEqual(generation["format"], self.request.response_schema)
        render_calls = [body for path, body in fake.calls if path == "/api/chat" and body.get("_debug_render_only")]
        self.assertEqual(len(render_calls), 1)
        # The counted request is the generated request (same messages and format).
        for key in ("model", "messages", "format"):
            self.assertEqual(render_calls[0][key], generation[key])
        await client.aclose()

    async def test_evidence_for_another_digest_or_tokenizer_blocks_generation(self) -> None:
        for identity, mismatch_field in (
            (self._identity(model_digest="0" * 64), "model_digest"),
            (self._identity(tokenizer_fingerprint="sha256:other"), "tokenizer_fingerprint"),
            (self._identity(ollama_version="0.40.13"), "ollama_version"),
        ):
            with self.subTest(identity=identity):
                self._write_evidence(identity)
                fake = FakeOllama(model_info=self.info, rendered=self.rendered)
                provider, client = self._provider(fake)
                with self.assertLogs(level="WARNING") as captured:
                    with self.assertRaises(self.errors.ModelBudgetUnverifiedError):
                        await provider.generate(self.request)
                records = [record for record in captured.records if record.name == self.client_module.logger.name]
                self.assertTrue(any(mismatch_field in record.identity_mismatch_fields for record in records))
                self.assertTrue(any(record.reason == "token_parity_identity_mismatch" for record in records))
                self.assertEqual(fake.generation_calls, [])
                await client.aclose()

    async def test_failed_parity_samples_block_generation(self) -> None:
        self._write_evidence(counted=40, runtime=41)
        fake = FakeOllama(model_info=self.info, rendered=self.rendered)
        provider, client = self._provider(fake)
        with self.assertLogs(level="WARNING") as captured:
            with self.assertRaises(self.errors.ModelBudgetUnverifiedError):
                await provider.generate(self.request)
        records = [record for record in captured.records if record.name == self.client_module.logger.name]
        self.assertTrue(any(record.reason == "token_parity_sample_mismatch" for record in records))
        self.assertTrue(any(record.sample_mismatch_indices == [0] for record in records))
        self.assertEqual(fake.generation_calls, [])
        await client.aclose()

    async def test_request_that_does_not_fit_is_rejected_before_generation(self) -> None:
        self._write_evidence()
        long_render = self.rendered + (" world" * 1000)
        fake = FakeOllama(model_info=self.info, rendered=long_render)
        provider, client = self._provider(fake, context_tokens=1024)
        with self.assertRaises(self.errors.ModelBudgetExceededError):
            await provider.generate(self.request)
        self.assertEqual(fake.generation_calls, [])
        await client.aclose()

    async def test_unsupported_tokenizer_or_invalid_render_blocks_generation(self) -> None:
        self._write_evidence()
        for fake in (
            FakeOllama(model_info=synthetic_model_info(pre="qwen2"), rendered=self.rendered),
            FakeOllama(model_info=self.info, rendered=""),
        ):
            with self.subTest(fake=fake):
                self.runtime_module._TOKENIZER_CACHE.clear()
                provider, client = self._provider(fake)
                with self.assertRaises(self.errors.ModelBudgetUnverifiedError):
                    await provider.generate(self.request)
                self.assertEqual(fake.generation_calls, [])
                await client.aclose()

    async def test_truncated_answer_is_rejected_and_parity_drift_is_logged(self) -> None:
        self._write_evidence()
        fake = FakeOllama(model_info=self.info, rendered=self.rendered)
        fake.done_reason = "length"
        provider, client = self._provider(fake)
        with self.assertRaises(self.errors.MalformedModelOutputError):
            await provider.generate(self.request)
        fake.done_reason = "stop"
        fake.prompt_eval_count = self.tokenizer.count(self.rendered) + 5
        with self.assertLogs(level="ERROR") as captured:
            await provider.generate(self.request)
        self.assertTrue(any("ollama_token_parity_drift" in line for line in captured.output))
        await client.aclose()

    async def test_tokenizer_is_fetched_once_per_installed_digest(self) -> None:
        self._write_evidence()
        fake = FakeOllama(model_info=self.info, rendered=self.rendered)
        provider, client = self._provider(fake)
        await provider.generate(self.request)
        await provider.generate(self.request)
        self.assertEqual(sum(1 for path, _ in fake.calls if path == "/api/show"), 1)
        await client.aclose()


@unittest.skipUnless(
    os.environ.get("MANNERAI_LLAMA_TOKENIZER_PARITY_DIR"),
    "Set MANNERAI_LLAMA_TOKENIZER_PARITY_DIR to a directory with tokenizer_meta.json "
    "(GGUF tokenizer keys of the installed model) and a reference tokenizer.json.",
)
class RealVocabularyParityTests(unittest.TestCase):
    def test_matches_reference_tokenizer_on_varied_text(self) -> None:
        import random

        from tokenizers import Tokenizer

        _prepare_ai_imports()
        module = importlib.import_module("llm.llama_bpe_tokenizer")
        directory = Path(os.environ["MANNERAI_LLAMA_TOKENIZER_PARITY_DIR"])
        meta = json.loads((directory / "tokenizer_meta.json").read_text(encoding="utf-8"))
        ours = module.LlamaBpeTokenizer(module.GgufTokenizerSpec.from_model_info(meta))
        reference = Tokenizer.from_file(str(directory / "tokenizer.json"))
        rng = random.Random(7)
        alphabet = "abcdefgXYZ 0123456789 \n\t\r.,;:!?'\"-—()[]{}<>|/\\@#$%^&*_+=~`éüñ日本語한국어🙂"
        samples = [
            "<|start_header_id|>system<|end_header_id|>\n\nCutting Knowledge Date: December 2023\n\n"
            "Return JSON.<|eot_id|><|start_header_id|>user<|end_header_id|>\n\n{\"a\": 1}<|eot_id|>"
            "<|start_header_id|>assistant<|end_header_id|>\n\n",
            "I'm here; they've 12345 678.9 items!!",
        ] + ["".join(rng.choice(alphabet) for _ in range(rng.randint(1, 300))) for _ in range(2000)]
        for sample in samples:
            self.assertEqual(ours.encode(sample), reference.encode(sample, add_special_tokens=True).ids)


if __name__ == "__main__":
    unittest.main()
