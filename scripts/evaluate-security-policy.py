"""Strict evaluation of completed, unfiltered Trivy image scans.

Only a separately reviewed, exact-image approval record can accept a HIGH or
CRITICAL. The raw scan files are never rewritten. Run in trusted CI or on a
verified downloaded artifact; a manifest does not authenticate its producer.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path

IMAGES = frozenset({
    *(f"converra-{s}:local" for s in ("gateway", "meeting", "ai", "search", "worker", "frontend")),
    *(f"converra-{s}:security-candidate" for s in ("postgres", "redis", "qdrant", "ollama")),
})
DIGEST = re.compile(r"sha256:[0-9a-f]{64}\Z")
CVE = re.compile(r"(?:CVE-\d{4}-\d{4,}|GHSA-[a-z0-9-]+|[A-Z][A-Z0-9-]+)\Z")
SEVERITIES = {"UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"}
THRESHOLD = {"HIGH", "CRITICAL"}
OWNER_COMMENT = re.compile(r"https://github\.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/(?:issues|pull)/[0-9]+#issuecomment-([0-9]+)\Z")
KEY = ("image", "image_id", "target", "package_type", "cve", "package", "installed", "severity")
APPROVAL_FIELDS = set(KEY) | {"status", "disposition", "advisory", "evidence", "controls", "residual_risk", "approved_by", "approval_ref", "approved_on", "expires_on"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f"duplicate JSON key: {key}")
            result[key] = value
        return result
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def key(row):
    return tuple(row[k] for k in KEY)


def scan_rows(directory):
    images = (directory / "images.txt").read_text(encoding="utf-8").splitlines()
    require(len(images) == len(IMAGES) and set(images) == IMAGES, "missing, duplicate or unexpected image")
    with (directory / "counts.tsv").open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        require(reader.fieldnames == ["image", "image_id", "HIGH", "CRITICAL"], "invalid counts header")
        counts = list(reader)
    require(len(counts) == len(IMAGES) and {r["image"] for r in counts} == IMAGES, "incomplete count records")
    reports = {}
    findings = []
    seen = set()
    for row in counts:
        image, image_id = row["image"], row["image_id"]
        require(bool(DIGEST.fullmatch(image_id)), "invalid image identity")
        filename = image_id[7:] + ".json"
        require(filename not in reports, "duplicate image identity")
        report = read_json(directory / filename)
        require(report.get("SchemaVersion") == 2 and report.get("ArtifactType") == "container_image", "invalid scan schema")
        require(report.get("ArtifactName") == image and report.get("Metadata", {}).get("ImageID") == image_id, "scan image identity mismatch")
        require(report.get("Trivy", {}).get("Version") == "0.77.0", "unexpected scanner version")
        require(report.get("Metadata", {}).get("OS", {}).get("Family") and report.get("Metadata", {}).get("OS", {}).get("Name"), "missing OS inventory")
        results = report.get("Results")
        require(isinstance(results, list) and results and any(r.get("Class") == "os-pkgs" for r in results), "missing scan results or OS package scan")
        totals = {name: 0 for name in THRESHOLD}
        for result in results:
            require(isinstance(result.get("Target"), str) and result["Target"] and isinstance(result.get("Type"), str) and result["Type"], "missing target/type")
            packages = result.get("Packages")
            require(isinstance(packages, list) and packages, "missing package inventory; scan must list all packages")
            vulnerabilities = result.get("Vulnerabilities", [])
            if vulnerabilities is None:
                vulnerabilities = []
            require(isinstance(vulnerabilities, list), "malformed vulnerability records")
            for vuln in vulnerabilities:
                sev = vuln.get("Severity")
                require(sev in SEVERITIES, "unknown severity label")
                if sev not in THRESHOLD:
                    continue
                finding = dict(image=image, image_id=image_id, target=result["Target"], package_type=result["Type"], cve=vuln.get("VulnerabilityID"), package=vuln.get("PkgName"), installed=vuln.get("InstalledVersion"), severity=sev)
                require(all(isinstance(finding[k], str) and finding[k].strip() for k in KEY), "incomplete finding identity")
                require(bool(CVE.fullmatch(finding["cve"])), "invalid vulnerability identifier")
                require(any(p.get("Name") == finding["package"] and p.get("ID") == vuln.get("PkgID") == finding["package"] + "@" + finding["installed"] for p in packages), "finding missing from inventory")
                require(key(finding) not in seen, "ambiguous duplicate finding identity")
                seen.add(key(finding))
                finding["fixed_version"] = vuln.get("FixedVersion", "")
                findings.append(finding)
                totals[sev] += 1
        require(all(str(totals[s]) == row[s] for s in THRESHOLD), "raw counts mismatch")
        reports[filename] = sha(directory / filename)
    require(set(p.name for p in directory.glob("*.json")) - {"scan-manifest.json", "policy-evaluation.json"} == set(reports), "missing or unexpected raw reports")
    return findings, reports


def sealed_files(directory, reports):
    names = {"images.txt", "counts.tsv", "trivy-version.txt"}
    for pattern in ("*.runtime-inventory.txt", "*.qdrant-entrypoint.txt", "*.qdrant-http.txt"):
        names.update(p.name for p in directory.glob(pattern))
    return {**reports, **{n: sha(directory / n) for n in sorted(names)}}


def seal(directory, revision):
    require(bool(re.fullmatch(r"[0-9a-f]{40}", revision)), "invalid source revision")
    _, reports = scan_rows(directory)
    files = sealed_files(directory, reports)
    manifest = {"schema": 1, "profile": "trivy-vuln-all-severities-all-packages", "revision": revision, "files": files}
    (directory / "scan-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def approval_digest(entries):
    # The comment URL is excluded so the owner can calculate and approve this
    # digest before the comment itself exists. Every other field is bound.
    canonical = sorted(({k: v for k, v in e.items() if k != "approval_ref"} for e in entries), key=key)
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def verify_owner_proofs(entries, proofs):
    require(isinstance(proofs, dict), "invalid owner approval evidence")
    groups = {}
    for entry in entries:
        groups.setdefault(entry["approval_ref"], []).append(entry)
    require(set(proofs) == set(groups), "missing or unexpected authenticated owner comment")
    for ref, group in groups.items():
        match = OWNER_COMMENT.fullmatch(ref)
        require(match is not None, "approval must reference an exact owner comment")
        proof = proofs[ref]
        require(proof.get("html_url") == ref and str(proof.get("id")) == match.group(1) and proof.get("user", {}).get("login") == "MeghnaTomar17" and proof.get("author_association") == "OWNER", "owner comment identity mismatch")
        require("Converra security exception approval sha256:" + approval_digest(group) in proof.get("body", "").splitlines(), "owner comment does not approve the exact exception batch")
        require(all(e["approved_on"] == proof.get("updated_at", "")[:10] for e in group), "owner approval date mismatch")


def fetch_owner_proofs(approvals_path, proof_path):
    # Executed only in the trusted GitHub runner with read-only repository token.
    entries = read_json(approvals_path)["exceptions"]
    proofs = {}
    for entry in entries:
        ref = entry["approval_ref"]
        match = OWNER_COMMENT.fullmatch(ref)
        require(match is not None, "approval must reference an exact owner comment")
        if ref not in proofs:
            result = subprocess.run(["gh", "api", "repos/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/issues/comments/" + match.group(1)], check=True, capture_output=True, text=True)
            raw = json.loads(result.stdout)
            proofs[ref] = {k: raw[k] for k in ("html_url", "id", "author_association", "updated_at")}
            proofs[ref]["user"] = {"login": raw["user"]["login"]}
            proofs[ref]["body"] = "\n".join(line for line in raw["body"].splitlines() if line.startswith("Converra security exception approval sha256:"))
    proof_path.write_text(json.dumps(proofs, indent=2) + "\n", encoding="utf-8")


def evaluate(directory, approvals_path, previous_path, today, owner_proofs=None):
    findings, reports = scan_rows(directory)
    manifest = read_json(directory / "scan-manifest.json")
    require(manifest.get("schema") == 1 and manifest.get("profile") == "trivy-vuln-all-severities-all-packages", "untrusted or filtered scan profile")
    require(bool(re.fullmatch(r"[0-9a-f]{40}", manifest.get("revision", ""))), "missing source revision")
    expected = sealed_files(directory, reports)
    require(manifest.get("files") == expected, "scan artifact integrity mismatch")
    for filename in reports:
        timestamp = datetime.fromisoformat(read_json(directory / filename)["CreatedAt"].replace("Z", "+00:00"))
        require(timestamp.tzinfo is not None and 0 <= (today - timestamp.date()).days <= 7, "stale or future scan")
    policy = read_json(approvals_path)
    require(set(policy) == {"schema", "exceptions"} and policy["schema"] == 1 and isinstance(policy["exceptions"], list), "invalid exception policy")
    approvals = {}
    for entry in policy["exceptions"]:
        require(isinstance(entry, dict) and set(entry) == APPROVAL_FIELDS, "incomplete or unexpected approval fields")
        require(all(isinstance(v, str) and v.strip() and v.strip() == v for v in entry.values()), "empty or malformed approval field")
        require(entry["status"] == "APPROVED" and entry["approved_by"] == "MeghnaTomar17", "unapproved exception")
        require(entry["disposition"] in {"NON_APPLICABLE", "MITIGATED"}, "invalid exception disposition")
        require(entry["image"] in IMAGES and DIGEST.fullmatch(entry["image_id"]) and entry["severity"] in THRESHOLD and CVE.fullmatch(entry["cve"]), "invalid approval identity")
        require(entry["advisory"].startswith("https://") and entry["approval_ref"].startswith("https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/"), "missing advisory or owner approval reference")
        approved, expires = date.fromisoformat(entry["approved_on"]), date.fromisoformat(entry["expires_on"])
        require(approved <= today <= expires and 0 < (expires - approved).days <= 31, "expired, future or excessive-duration exception")
        k = key(entry)
        require(k not in approvals, "duplicate exception")
        approvals[k] = entry
    verify_owner_proofs(list(approvals.values()), owner_proofs or {})
    accepted, unresolved = [], []
    for finding in findings:
        entry = approvals.pop(key(finding), None)
        if entry is None:
            unresolved.append(finding)
        else:
            accepted.append({**finding, "approval": entry})
    require(not approvals, "stale or mismatched exception (no exact current finding)")
    current = {(r["image"], r["cve"], r["package"], r["installed"], r["target"], r["package_type"]) for r in findings}
    absent = []
    if previous_path:
        with previous_path.open(encoding="utf-8", newline="") as stream:
            for r in csv.DictReader(stream):
                k = tuple(r[f] for f in ("image", "cve", "package", "installed", "target", "package_type"))
                if k not in current:
                    absent.append(dict(zip(("image", "cve", "package", "installed", "target", "package_type"), k)))
    return {"status": "FAIL" if unresolved else "PASS", "revision": manifest["revision"], "threshold": sorted(THRESHOLD), "raw_high_critical": len(findings), "accepted": accepted, "unresolved": unresolved, "previous_observations_absent_from_current_scan": absent, "note": "Absent historical findings are not proof of a patch without change evidence."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--seal-revision")
    parser.add_argument("--approvals", type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--owner-proof", type=Path)
    parser.add_argument("--fetch-owner-proof", action="store_true")
    args = parser.parse_args()
    try:
        if args.seal_revision:
            seal(args.directory, args.seal_revision)
            return 0
        require(args.approvals is not None, "approval policy required")
        if args.fetch_owner_proof:
            require(args.owner_proof is not None, "owner proof output path required")
            fetch_owner_proofs(args.approvals, args.owner_proof)
        proofs = read_json(args.owner_proof) if args.owner_proof else {}
        result = evaluate(args.directory, args.approvals, args.previous, datetime.now(timezone.utc).date(), proofs)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as exc:
        result = {"status": "FAIL", "evaluation_error": str(exc)}
    (args.directory / "policy-evaluation.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: len(v) if isinstance(v, list) else v for k, v in result.items()}))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
