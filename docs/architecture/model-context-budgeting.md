# Model Context and Token Budgeting

## Runtime provider

AI Service and the background worker compose the exact registered provider/model
pair `ollama` / `llama3.2:3b`. Application composition has no OpenAI or other
paid-provider fallback. The Ollama adapter sends the two assembled chat messages
and, when present, the Pydantic JSON schema to `/api/chat`. Automated tests use
in-process HTTP fakes and do not contact Ollama.

The local Ollama version and installed tag names were reported by the user from
their Windows PowerShell. The repository does not pin the local model digest.
Ollama's published `llama3.2:3b` metadata reports an architecture context of
131,072 tokens, but that is not the effective `num_ctx` configured for the
running Ollama process. The application's effective limit is therefore unknown.
The model's local output ceiling is also not configured or verified.

## Finite output contracts (not a token budget)

Agent output contracts now impose finite item and string-length limits:

| Output | Maximums |
| --- | --- |
| Summary | 8,000 characters; 20 topics of at most 120 characters |
| Tasks | 100 tasks; title 300, description 2,000, assignee 200 characters |
| Decisions | 100 decisions; statement 1,000, context 2,000, 50 participants of at most 200 characters |
| Follow-ups | 20 drafts; subject 200, body HTML 8,000, 20 recipients; name 200 and email 254 characters |
| Insights | 50 insights; title 300 and description 2,000 characters |
| Cross-meeting answer | Existing 8,000-character answer; at most 100 evidence IDs of at most 64 characters |

These are application output-contract caps intended to bound response shape and
reject oversized results consistently. They are not token counts, do not establish
that a complete valid response fits a chosen output reserve, and do not authorize
generation. In particular, character length cannot be substituted for tokenizer
accounting. An explicit `num_predict` policy still requires product acceptance of
the per-operation response limits and a verified model/runtime budget.

The initial caps allow substantial per-meeting material while limiting pathological
collections and very long fields. If a generated result exceeds a cap, validation
rejects that operation; the application does not truncate it. Revisit these limits
using real product usage before treating them as durable product guarantees.

## Budget status and enforcement

`llm.token_budget.TokenBudgetService` assesses every request against a
per-agent policy. A request may be generated only when its **exact** input
token count plus the agent's output reserve plus a safety margin fits the
effective context. Anything unknown is `unverified` and blocks generation
before a generation request is sent.

### How the gate is satisfied (Phase 2)

| Input | Source | Enforcement |
| --- | --- | --- |
| Effective context | `AI_CONTEXT_TOKENS` (default 8192) | Sent as `num_ctx` on every request; must not exceed the installed model's `llama.context_length` read from Ollama |
| Output ceiling and per-agent reserves | `AI_MAX_OUTPUT_TOKENS` (default 4096); `llm/budget_policy.py` | Reserve sent as `num_predict`; an answer that hits it (`done_reason=length`) is rejected, never accepted truncated |
| Safety margin | `AI_BUDGET_SAFETY_MARGIN_TOKENS` (default 256) | Added to every fit check |
| Rendered prompt | Ollama `/api/chat` with `_debug_render_only` | The counted body is built by the same `build_chat_payload()` as the generation body (same messages and `format`) |
| Tokenizer | The installed model's own GGUF tokenizer from `/api/show` (`verbose`) | `llm/llama_bpe_tokenizer.py`; only `gpt2` + `llama-bpe` is accepted; cached per installed digest |
| Parity evidence | `.mannerai/ollama-token-parity.json` (or `AI_TOKEN_PARITY_EVIDENCE_PATH`) | Must match the running Ollama version, installed model digest and tokenizer fingerprint, with every sample's count equal to the runtime's `prompt_eval_count` |

Default per-agent output reserves (`num_predict`): summary 1536, tasks 2048,
decisions 2048, follow-ups 3072, insights 2048, cross-meeting answer 2048.
They are sized from the output contracts above and are product policy to
review against real usage.

Without an evidence file the provider makes **no** request at all and raises
`ModelBudgetUnverifiedError`, exactly as before. With evidence, the provider:

1. reads `/api/version` and `/api/tags` (cheap) and, once per installed digest,
   `/api/show` to build the tokenizer;
2. rejects generation if the evidence does not match that identity;
3. renders and counts the request, then rejects it as `exceeds_budget` if it
   does not fit;
4. generates with explicit `num_ctx` and `num_predict`;
5. logs `ollama_token_parity_drift` if Ollama ever reports a larger
   `prompt_eval_count` than was counted (cached prefixes can only make it
   smaller).

No transcript is truncated, reordered, chunked, or discarded. A meeting whose
transcript does not fit fails visibly with `exceeds_budget`; hierarchical
chunking remains future work.

### Recording parity evidence (operator step)

Run once per machine, and again after upgrading Ollama or re-pulling the model:

```powershell
& .\.venv\Scripts\python.exe backend\scripts\ollama_token_parity_calibrate.py --allow-generation
```

The script builds the real agent requests (all five agents at three transcript
sizes, plus a cross-meeting answer) over **synthetic** transcripts, counts each
with the production counter, unloads the model, and sends the same request with
`num_predict: 1` and `keep_alive: 0` so Ollama evaluates the whole prompt cold.
It writes evidence only when every count equals `prompt_eval_count`, prints
counts only (never prompt text), and exits non-zero otherwise.

### Verification performed in development

* The tokenizer was built from the GGUF header of the published
  `llama3.2:3b` model blob (`sha256:dde5aa3f…`, 128,256 tokens, 280,147 merges)
  and compared with the independent Hugging Face `tokenizer.json` for
  Llama-3.2-3B-Instruct on 3,013 strings (template-shaped text with control
  tokens, Unicode, emoji, CRLF, contractions, long runs): identical token ids.
  The opt-in test `RealVocabularyParityTests` repeats this when
  `MANNERAI_LLAMA_TOKENIZER_PARITY_DIR` points at the two files.
* The calibration script was exercised end to end against an in-process
  Ollama double. Parity with the **real** Ollama runtime has not been measured
  in development (no Ollama runtime was available); that is exactly what the
  operator step above records, and generation stays blocked until it passes.

