"""Exact Llama-3 BPE tokenizer built from a model's own GGUF vocabulary.

The vocabulary, merges, token types and BOS id are taken from the installed
model (Ollama ``/api/show`` with ``verbose=true`` returns the GGUF tokenizer
metadata), never from a separately downloaded tokenizer. Only the
``gpt2`` model with the ``llama-bpe`` pre-tokenizer is supported; any other
tokenizer is rejected so an unverified tokenizer can never be used to count.

Behaviour mirrors llama.cpp / Ollama for ``llama-bpe``:

* control tokens (GGUF token type 3) that appear in rendered text are parsed
  as single special tokens (templates are tokenized with special parsing);
* the Llama-3 split regex is applied, then byte-level BPE with
  ``ignore_merges`` (a pre-token already in the vocabulary is one token);
* a BOS token is prepended when ``add_bos`` is true, even if the text
  already starts with one (llama.cpp and Ollama do the same, with a warning).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Sequence

LLAMA3_SPLIT_PATTERN = (
    r"(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}{1,3}"
    r"| ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"
)
GGUF_TOKEN_TYPE_CONTROL = 3
SUPPORTED_TOKENIZER_MODEL = "gpt2"
SUPPORTED_PRE_TOKENIZER = "llama-bpe"


class UnsupportedTokenizerError(ValueError):
    """The model's tokenizer is not one this module can count exactly."""


@dataclass(frozen=True)
class GgufTokenizerSpec:
    """Tokenizer metadata exactly as stored in the model's GGUF header."""

    model: str
    pre: str
    tokens: tuple[str, ...]
    token_types: tuple[int, ...]
    merges: tuple[str, ...]
    bos_token_id: int
    add_bos: bool = True

    @classmethod
    def from_model_info(cls, model_info: dict[str, Any]) -> GgufTokenizerSpec:
        """Build from Ollama ``/api/show`` ``model_info`` (GGUF key/values)."""
        try:
            tokens = model_info["tokenizer.ggml.tokens"]
            token_types = model_info["tokenizer.ggml.token_type"]
            merges = model_info["tokenizer.ggml.merges"]
            bos = model_info["tokenizer.ggml.bos_token_id"]
            model = model_info["tokenizer.ggml.model"]
            pre = model_info["tokenizer.ggml.pre"]
        except KeyError as error:
            raise UnsupportedTokenizerError(
                f"Model metadata lacks tokenizer key {error.args[0]!r}."
            ) from None
        add_bos = model_info.get("tokenizer.ggml.add_bos_token", True)
        if (
            not isinstance(tokens, list)
            or not isinstance(token_types, list)
            or not isinstance(merges, list)
            or len(tokens) != len(token_types)
            or not tokens
            or not merges
            or type(bos) is not int
            or not 0 <= bos < len(tokens)
            or type(add_bos) is not bool
        ):
            raise UnsupportedTokenizerError("Model tokenizer metadata is malformed.")
        return cls(
            model=str(model),
            pre=str(pre),
            tokens=tuple(str(item) for item in tokens),
            token_types=tuple(int(item) for item in token_types),
            merges=tuple(str(item) for item in merges),
            bos_token_id=bos,
            add_bos=add_bos,
        )

    def fingerprint(self) -> str:
        """Stable SHA-256 over everything that influences token counts."""
        digest = hashlib.sha256()
        header = json.dumps(
            {
                "model": self.model,
                "pre": self.pre,
                "bos": self.bos_token_id,
                "add_bos": self.add_bos,
                "vocab": len(self.tokens),
                "merges": len(self.merges),
            },
            sort_keys=True,
        )
        digest.update(header.encode())
        for section in (self.tokens, self.merges):
            for item in section:
                digest.update(item.encode("utf-8", "surrogatepass"))
                digest.update(b"\x00")
        digest.update(bytes(min(item, 255) for item in self.token_types))
        return f"sha256:{digest.hexdigest()}"


class LlamaBpeTokenizer:
    """Count tokens of rendered prompt text for a ``llama-bpe`` GGUF model."""

    def __init__(self, spec: GgufTokenizerSpec) -> None:
        if spec.model != SUPPORTED_TOKENIZER_MODEL or spec.pre != SUPPORTED_PRE_TOKENIZER:
            raise UnsupportedTokenizerError(
                "Only GGUF 'gpt2' tokenizers with the 'llama-bpe' pre-tokenizer are supported."
            )
        try:
            from tokenizers import AddedToken, Regex, Tokenizer, decoders, models, pre_tokenizers
        except ImportError:  # pragma: no cover - dependency is pinned
            raise UnsupportedTokenizerError("The 'tokenizers' package is not installed.") from None

        vocab = {token: index for index, token in enumerate(spec.tokens)}
        if len(vocab) != len(spec.tokens):
            raise UnsupportedTokenizerError("Model vocabulary contains duplicate tokens.")
        merges: list[tuple[str, str]] = []
        for merge in spec.merges:
            left, separator, right = merge.partition(" ")
            if not separator or not left or not right:
                raise UnsupportedTokenizerError("Model merges are malformed.")
            merges.append((left, right))

        tokenizer = Tokenizer(
            models.BPE(vocab=vocab, merges=merges, ignore_merges=True, byte_fallback=False)
        )
        tokenizer.pre_tokenizer = pre_tokenizers.Sequence(
            [
                pre_tokenizers.Split(Regex(LLAMA3_SPLIT_PATTERN), behavior="isolated", invert=False),
                pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=False),
            ]
        )
        tokenizer.decoder = decoders.ByteLevel()
        control_tokens = [
            AddedToken(token, special=True, normalized=False)
            for token, token_type in zip(spec.tokens, spec.token_types)
            if token_type == GGUF_TOKEN_TYPE_CONTROL
        ]
        tokenizer.add_special_tokens(control_tokens)
        self._tokenizer = tokenizer
        self._bos_token_id = spec.bos_token_id
        self._add_bos = spec.add_bos
        self.fingerprint = spec.fingerprint()

    def encode(self, text: str) -> list[int]:
        """Token ids for rendered prompt text, exactly as the runtime counts them."""
        if not isinstance(text, str):
            raise TypeError("Rendered prompt text must be a string.")
        ids = list(self._tokenizer.encode(text, add_special_tokens=False).ids)
        if self._add_bos:
            ids.insert(0, self._bos_token_id)
        return ids

    def count(self, text: str) -> int:
        return len(self.encode(text))

    def encode_batch(self, texts: Sequence[str]) -> list[list[int]]:
        return [self.encode(text) for text in texts]


__all__ = [
    "GgufTokenizerSpec",
    "LLAMA3_SPLIT_PATTERN",
    "LlamaBpeTokenizer",
    "UnsupportedTokenizerError",
]
