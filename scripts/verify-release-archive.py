"""Verify Docker-save config identity and the sealed raw reports before reuse."""
import csv
import importlib.util
import json
import hashlib
import sys
import tarfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("policy", Path(__file__).with_name("evaluate-security-policy.py"))
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


def verify(root, revision, current=None):
    scans = root / "scans"
    findings, reports = policy.scan_rows(scans)
    manifest = policy.read_json(scans / "scan-manifest.json")
    expected = policy.sealed_files(scans, reports)
    policy.require(manifest == {"schema": 1, "profile": "trivy-vuln-all-severities-all-packages", "revision": revision, "files": expected}, "archived raw scan integrity/revision mismatch")
    policy.require((root / "revision.txt").read_text().strip() == revision, "archive revision mismatch")
    with (scans / "counts.tsv").open(newline="") as f:
        ids = {r["image"]: r["image_id"][7:] for r in csv.DictReader(f, delimiter="\t")}
    if current is not None:
        current_findings, _ = policy.scan_rows(current)
        compare = lambda rows: {policy.key(r): r["fixed_version"] for r in rows}
        policy.require(compare(findings) == compare(current_findings), "findings or fix availability changed since Stage A")
        with (current / "counts.tsv").open(newline="") as f:
            current_ids = {r["image"]: r["image_id"][7:] for r in csv.DictReader(f, delimiter="\t")}
        policy.require(current_ids == ids, "current scan image identity changed")
        print("Current scan matches Stage A identities, findings and fix availability")
        return
    configs = set()
    save_manifest = None
    # Streaming validation, no extraction or execution of archive contents.
    with tarfile.open(root / "images.tar.gz", mode="r|gz") as tar:
        for member in tar:
            name = member.name.removeprefix("./")
            digest = Path(name).name.removesuffix(".json")
            if name == "manifest.json" or digest in ids.values():
                policy.require(member.isfile() and member.size <= 16 * 1024 * 1024, "invalid archive metadata")
                data = tar.extractfile(member).read()
                if name == "manifest.json":
                    policy.require(save_manifest is None, "duplicate archive manifest")
                    save_manifest = json.loads(data)
                else:
                    policy.require(hashlib.sha256(data).hexdigest() == digest, "archive config digest mismatch")
                    configs.add(digest)
    policy.require(isinstance(save_manifest, list), "missing Docker save manifest")
    tags = {}
    for entry in save_manifest:
        digest = Path(entry["Config"]).name.removesuffix(".json")
        for tag in entry.get("RepoTags") or []:
            policy.require(tag not in tags, "duplicate archived tag")
            tags[tag] = digest
    policy.require(tags == ids and configs == set(ids.values()), "archive does not contain exactly the ten scanned images")
    print(f"Verified {len(tags)} exact config digests and {len(reports)} sealed raw reports")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]) if len(sys.argv) > 3 else None)
