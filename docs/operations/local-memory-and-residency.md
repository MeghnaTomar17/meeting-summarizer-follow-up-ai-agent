# Local memory, model residency and admission (stabilization Gate G3, IMP-07)

Read from the code and the Task 06 launcher. **Not measured here** (no Ollama on the
authoring machine); the live guide has the sampling procedure. No OOM has been observed
and none is claimed.

## What the code does today

| Concern | Current behavior | Where |
|---|---|---|
| Generation admission | One generation at a time across the AI service and the Celery agents, using an OS file lock (`MANNERAI_LOCAL_GENERATION_LOCK`). Agents wait up to 300 s for the slot. An interactive answer fails fast ("busy") **unless** `TASK06_WAIT_FOR_GENERATION_SLOT=1`, which the launcher sets for the AI service, so it waits up to 300 s. The lock is released when the handle closes, including on cancellation or timeout. | `ai-service/llm/ollama_client.py` (`local_generation_slot`), `scripts/task06.py` |
| Generation residency | `keep_alive: "30s"` when `MANNERAI_SHORT_RESIDENCY=1` (launcher: AI and Celery). Otherwise Ollama's default. | `ai-service/llm/ollama_runtime.py:67` |
| Embedding residency | `keep_alive: 0` (unload right after each embed) when `MANNERAI_RELEASE_EMBEDDINGS=1`; **the launcher sets it for Search**. | `search-service/embeddings/ollama_provider.py:82`, `scripts/task06.py:106` |
| Concurrency | Celery consumer concurrency 1, prefetch 1; one indexing request at a time per job. | `scripts/task06.py` |
| Low-memory protection | The launcher samples available RAM every 3 s, warns, and refuses startup below 2.5 GiB (2 GiB while launching). Warnings are never removed. | `scripts/task06_stack.py` |

## What this explains and what it does not

* Generation (about 3.1 GiB) stays resident for 30 s after its last call and the embedding
  model (about 1.2 GiB) is loaded only while embedding. Both can therefore be resident for
  up to about 30 s when indexing starts right after a generation: roughly 4.3 GiB plus the
  OS on a machine that also runs the UI, Docker and the other services. That matches the
  observed "both occasionally resident" and the low-memory warnings. It is a plausible
  cause, not a measured one.
* The 0.33 GiB available at one answer-time sample and the 0.64 GiB sampled minimum were
  taken at different times and are not comparable.
* Prompt size drives the KV cache and prefill. This work cuts the answer prompt sharply
  (see `answer-pipeline.md`), which lowers transient memory and prefill time for answers.
  It adds no model process and does not change admission, residency or lease behavior.

## Decision

No residency or admission change was made: the options below trade memory for reload
latency on every agent call, which is not justified without numbers.

| Option | Effect | Cost |
|---|---|---|
| Generation `keep_alive` 0 | Never both resident | A reload (several seconds to tens of seconds on CPU) per agent call, 5 per job |
| Longer generation `keep_alive` | Fewer reloads | Longer overlap with embedding |
| Delay indexing until the generation model has unloaded | No overlap | Slower time to searchable |
| Do nothing (current) | Short overlap, warnings possible | Risk only on low-RAM machines |

Decision rule for the live run: if the sampled **minimum available RAM** during three
back-to-back meetings stays above 1.5 GiB and no process dies, keep the current policy.
If it drops below 1 GiB or a process is killed, try generation `keep_alive` 0 for the
Celery consumer only and compare job time and minimum RAM. Document local minimum
resources as measured; keep production recommendations separate and labelled as estimates.

## Cancellation and timeouts

The slot is released on cancellation (verified by reading the context manager). Whether
Ollama stops generating after the client disconnects, and when the model unloads
afterwards, is **unverified**; the live guide checks that the next request starts cleanly
and that memory returns after the `keep_alive`.
