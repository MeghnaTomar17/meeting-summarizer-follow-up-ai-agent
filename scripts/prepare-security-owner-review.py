"""Rebind reviewed evidence only to matching exact-image observations; no activation.

The historical inventory supplies individual advisory analysis, not approval.
Unknown or changed findings and missing controls block the proposed package.
"""
import csv
import importlib.util
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location("policy", Path(__file__).with_name("evaluate-security-policy.py"))
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


def evidence_key(row):
    return tuple(row[k] for k in policy.KEY if k != "image_id")


def prepare(scans, inventory, output, *, historical=False, archive_hash=None):
    policy.require(historical or (archive_hash and re.fullmatch(r"[0-9a-f]{64}", archive_hash)), "exact archive SHA required")
    observations, _ = policy.scan_rows(scans)
    old = list(csv.DictReader(inventory.open(encoding="utf-8-sig", newline="")))
    lookup = {evidence_key(row): row for row in old}
    policy.require(len(lookup) == len(old), "duplicate historical observations")
    policy.require({evidence_key(row) for row in observations} == set(lookup), "changed findings require individual reassessment")
    now = datetime.now(timezone.utc).date()
    entries, detailed = [], []
    for finding in observations:
        row = dict(lookup[evidence_key(finding)])
        policy.require(finding["fixed_version"] == row["scanner_fix"], "changed fix availability requires review")
        image_id = finding["image_id"][7:]
        runtime_path = scans / (image_id + ".runtime-inventory.txt")
        runtime = runtime_path.read_text(encoding="utf-8")
        is_qdrant = finding["image"] == "converra-qdrant:security-candidate"
        policy.require(re.search(r"^CapEff:\s+0+$", runtime, re.M) and re.search(r"^NoNewPrivs:\s+1$", runtime, re.M), "required runtime capability controls missing")
        if is_qdrant:
            policy.require(re.search(r"^CapBnd:\s+0+$", runtime, re.M), "Qdrant capability bounding set not empty")
        else:
            policy.require("uid=10001(appuser)" in runtime, "backend user changed")
        if row["cve"] == "CVE-2026-146838":
            policy.require("Locales:\nC\nC.utf8\nPOSIX\n" in runtime and re.search(r'^LC_CTYPE="(?:C\.UTF-8|POSIX)"$', runtime, re.M), "affected locale may be reachable")
            row["disposition"] = "PROPOSE_NON_APPLICABLE"
            row["evidence"] += " Current exact inventory lists only C, C.utf8, POSIX; LC_CTYPE C.UTF-8 or POSIX. CP1255 yi_US unavailable; CP1258 has no supported locale. Debian stable unfixed (tracker marks minor/no DSA); no application locale-selection path."
            row["verification_required"] = "Preserve operator-controlled C/UTF-8 locale, no generated yi_US locale or user-controlled locale conversion; reassess on package/config change."
            row["residual_risk"] = "Affected conversion could become reachable if locale configuration or native call paths change; review stable glibc update and expiry."
        elif is_qdrant and row["cve"] == "CVE-2026-54369":
            policy.require(not re.search(r"libacl\.so[^\n]*=>", runtime), "Qdrant native ACL linkage found")
            row["disposition"] = "PROPOSE_MITIGATED"
            row["evidence"] += " Current exact image CapEff/CapBnd zero, NoNewPrivs1; native ldd has no libacl. Guarded same-source variant starts as bash entrypoint then native Qdrant, stores synthetic point through restart and passes collection/owner tests. No application ACL pathname caller; libacl remains for coreutils/tar/sed/passwd."
            row["verification_required"] = "Keep cap_drop ALL, no-new-privileges, private network, only dedicated Qdrant storage; inspect exact entrypoint for privileged ACL operations on attacker-controlled paths. No untrusted shell, backup extraction, or host mounts."
            row["residual_risk"] = "Root owns its storage even without capabilities; a new privileged pathname ACL operation on a symlink or post-compromise shell could expose files. Reassess Debian point release."
        if is_qdrant and row["disposition"] == "PROPOSE_MITIGATED":
            if not historical:
                entrypoint = (scans / (image_id + ".qdrant-entrypoint.txt")).read_text(encoding="utf-8")
                http = (scans / (image_id + ".qdrant-http.txt")).read_text(encoding="utf-8")
                policy.require(re.search(r"^CapBnd:\s+0+$", entrypoint, re.M) and len(http.splitlines()) == 4 and all(line.endswith(" 404") for line in http.splitlines()), "missing exact Qdrant process/dashboard controls")
                policy.require(not re.search(r"\b(?:setfacl|getfacl|acl_set_file|acl_get_file)\b", entrypoint), "ACL caller in Qdrant entrypoint requires reassessment")
                row["evidence"] += " Exact scanned image: entrypoint and zero capability evidence; dashboard, asset and SBOM routes returned 404. Review recorded entrypoint and HTTP evidence."
            else:
                row["evidence"] += " Exact asset/entrypoint probe still required in Stage A; variant 404/persistence evidence does not prove exact aggregate image."
        policy.require(row["disposition"] in {"PROPOSE_NON_APPLICABLE", "PROPOSE_MITIGATED"}, "unresolved technical disposition")
        row.update(image_id=finding["image_id"], artifact="51027135905/candidate-scans" if historical else "Stage A/reviewable-images/scans", approval="NOT_APPROVED", gate_status="UNRESOLVED", proposed_expiry=str(now+timedelta(days=30)), runtime_evidence_ref=f"{image_id}.json; {runtime_path.name}")
        # Avoid carrying a prior image's identity as if it were this build's.
        row["evidence"] += f" Current exact image {finding['image_id']}; runtime inventory {runtime_path.name} SHA256 {policy.sha(runtime_path)}."
        if archive_hash:
            row["evidence"] += f" release_archive_sha256={archive_hash}."
        detailed.append(row)
        entries.append({**{k:finding[k] for k in policy.KEY}, "status":"PROPOSED", "disposition":row["disposition"].removeprefix("PROPOSE_"), "advisory":row["advisory"], "evidence":row["evidence"], "controls":row["verification_required"], "residual_risk":row["residual_risk"], "approved_by":"", "approval_ref":"", "approved_on":"", "expires_on":row["proposed_expiry"]})
    output.mkdir(parents=True, exist_ok=True)
    with (output / "owner-review.csv").open("w", encoding="utf-8", newline="") as f:
        writer=csv.DictWriter(f, fieldnames=list(detailed[0])); writer.writeheader(); writer.writerows(detailed)
    (output / "owner-review.json").write_text(json.dumps({"schema":1,"exceptions":entries}, indent=2)+"\n",encoding="utf-8")
    print(f"Prepared {len(entries)} individual NOT_APPROVED proposals; historical={historical}")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), historical="--historical" in sys.argv[4:], archive_hash=None if "--historical" in sys.argv[4:] else sys.argv[4])
