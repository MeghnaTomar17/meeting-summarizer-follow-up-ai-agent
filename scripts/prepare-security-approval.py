"""Prepare the owner comment digest, then materialize policy only after review.

This does NOT authenticate the comment locally. Trusted Stage B queries GitHub
and rejects absent, forged, edited, expired or incorrect owner approval.
"""
import argparse
import importlib.util
import json
from datetime import date, timedelta
from pathlib import Path

spec=importlib.util.spec_from_file_location("policy", Path(__file__).with_name("evaluate-security-policy.py"))
policy=importlib.util.module_from_spec(spec); spec.loader.exec_module(policy)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("directory", type=Path, help="verified Stage A reviewable-images artifact")
    parser.add_argument("run_id", type=int)
    parser.add_argument("approval_date", type=date.fromisoformat)
    parser.add_argument("--owner-comment", help="exact owner comment URL after owner posts digest")
    args=parser.parse_args()
    root=args.directory
    manifest=policy.read_json(root / "scans/scan-manifest.json")
    revision=manifest["revision"]
    sums={name: digest for digest, name in (line.split(maxsplit=1) for line in (root/"images.sha256").read_text().splitlines())}
    archive_hash=sums["images.tar.gz"]
    policy.require(policy.sha(root/"scans/scan-manifest.json") == sums["scans/scan-manifest.json"], "manifest hash mismatch")
    # Hash the potentially large archive in chunks, never read it entirely into RAM.
    import hashlib
    h=hashlib.sha256()
    with (root/"images.tar.gz").open("rb") as f:
        for chunk in iter(lambda:f.read(4*1024*1024),b""): h.update(chunk)
    policy.require(h.hexdigest()==archive_hash,"archive hash mismatch")
    draft=policy.read_json(root/"owner-review/owner-review.json")
    entries=draft["exceptions"]
    findings,_=policy.scan_rows(root/"scans")
    policy.require(len(entries)==len(findings) and {policy.key(e) for e in entries}=={policy.key(f) for f in findings},"review does not exactly cover scan")
    for entry in entries:
        policy.require(entry["status"]=="PROPOSED" and entry["approved_by"]=="" and entry["approval_ref"]=="" and "release_archive_sha256="+archive_hash in entry["evidence"], "not a Stage A proposal")
        entry.update(status="APPROVED",approved_by="MeghnaTomar17", approved_on=str(args.approval_date), expires_on=str(args.approval_date+timedelta(days=30)), approval_ref=args.owner_comment or "")
    print("Converra security exception approval sha256:"+policy.approval_digest(entries))
    print("Release archive SHA256:", archive_hash, "revision:", revision, "expiry:", args.approval_date+timedelta(days=30))
    if args.owner_comment:
        policy.require(policy.OWNER_COMMENT.fullmatch(args.owner_comment), "invalid exact owner comment URL")
        # Only after the owner posts the exact digest. CI verifies authenticity.
        target=Path("infrastructure/production")
        (target/"security-policy.json").write_text(json.dumps({"schema":1,"exceptions":entries},indent=2)+"\n",encoding="utf-8")
        (target/"reviewed-image-source.json").write_text(json.dumps({"run_id":args.run_id,"revision":revision,"archive_sha256":archive_hash,"scan_manifest_sha256":sums["scans/scan-manifest.json"]},indent=2)+"\n",encoding="utf-8")
        print("Wrote review metadata; Stage B must authenticate the owner comment before acceptance.")


if __name__=="__main__": main()
