"""Explicit Linux calibration, or fail-closed check of previously calibrated identity."""
import argparse
import asyncio
import hashlib
from pathlib import Path

import httpx
from ollama_token_parity_calibrate import calibrate, build_probe_requests
from llm.ollama_runtime import OllamaRuntime, TokenParityEvidence

BASE_URL = "http://ollama:11434"
MODEL = "llama3.2:3b"
EMBEDDING = "qwen3-embedding:0.6b"
GEN_DIGEST = "a80c4f17acd55265feec403c7aef86be0c25983ab279d83f3bcd3abbcb5b8b72"
EMBED_DIGEST = "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d"
REVIEWED = Path("/app/reviewed-parity.json")
EVIDENCE = Path("/app/parity/linux-parity.json")


async def verify(allow_generation):
    if hashlib.sha256(REVIEWED.read_bytes()).hexdigest() != "57e7bde3a0ebef7030edfbac181d7bbe64f0ec085a476e785312b500f7699681":
        raise SystemExit("Reviewed parity evidence checksum mismatch")
    async with httpx.AsyncClient(timeout=180, trust_env=False) as client:
        version = (await client.get(BASE_URL + "/api/version")).raise_for_status().json()["version"]
        tags = {m["name"]: m["digest"].removeprefix("sha256:") for m in
                (await client.get(BASE_URL + "/api/tags")).raise_for_status().json()["models"]}
        if version != "0.40.25" or tags.get(MODEL) != GEN_DIGEST or tags.get(EMBEDDING) != EMBED_DIGEST:
            raise SystemExit("Ollama version/model digest mismatch")
        identity, _ = await OllamaRuntime(client, BASE_URL, MODEL).inspect()
        reviewed = TokenParityEvidence.load(REVIEWED)
        if not reviewed or not reviewed.matches(identity):
            raise SystemExit("Runtime identity differs from reviewed evidence")
        if allow_generation:
            # Fresh synthetic probe, not any meeting or user data.
            response = (await client.post(BASE_URL + "/api/embed", json={
                "model": EMBEDDING, "input": ["Converra synthetic embedding probe"],
                "dimensions": 1024, "keep_alive": 0,
            })).raise_for_status().json()
            if len(response.get("embeddings", [])) != 1 or len(response["embeddings"][0]) != 1024:
                raise SystemExit("Embedding dimension mismatch")
            temporary = EVIDENCE.with_suffix(".tmp")
            temporary.unlink(missing_ok=True)
            if await calibrate(BASE_URL, MODEL, temporary) != 0:
                raise SystemExit("Linux calibration failed")
            temporary.replace(EVIDENCE)
        evidence = TokenParityEvidence.load(EVIDENCE)
        expected = {name for name, _ in build_probe_requests()}
        if not evidence or not evidence.matches(identity) or len(evidence.samples) != len(expected) or {s["scope"] for s in evidence.samples} != expected:
            raise SystemExit("Missing or mismatched Linux calibration; run explicit calibration")
        print("Ollama version, both model digests, tokenizer identity and all Linux parity cases verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-generation", action="store_true")
    asyncio.run(verify(parser.parse_args().allow_generation))
