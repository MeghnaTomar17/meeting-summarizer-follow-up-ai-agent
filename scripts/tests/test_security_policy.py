import csv
import hashlib
import importlib.util
import json
import tempfile
import io
import tarfile
import shutil
import unittest
from datetime import date
from pathlib import Path

spec = importlib.util.spec_from_file_location("security_policy", Path(__file__).parents[1] / "evaluate-security-policy.py")
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)
TODAY = date(2026, 12, 22)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.approvals = self.root / "approvals.txt"
        self.approvals.write_text('{"schema": 1, "exceptions": []}')
        self.finding = None
        self.proofs = {}
        with (self.root / "counts.tsv").open("w", newline="") as f:
            writer = csv.writer(f, delimiter="\t")
            writer.writerow(["image", "image_id", "HIGH", "CRITICAL"])
            for i, image in enumerate(sorted(policy.IMAGES)):
                digest = "sha256:" + hashlib.sha256(image.encode()).hexdigest()
                vuln = {"VulnerabilityID": "CVE-2026-12345", "PkgName": "fixture", "PkgID": "fixture@1.2.3", "InstalledVersion": "1.2.3", "Severity": "HIGH"}
                target = image + " (debian)"
                report = {"SchemaVersion": 2, "ArtifactType": "container_image", "ArtifactName": image, "CreatedAt": "2026-12-22T00:00:00Z", "Trivy": {"Version": "0.77.0"}, "Metadata": {"ImageID": digest, "OS": {"Family": "debian", "Name": "13"}}, "Results": [{"Target": target, "Type": "debian", "Class": "os-pkgs", "Packages": [{"ID": "fixture@1.2.3", "Name": "fixture", "Version": "1.2.3"}], "Vulnerabilities": [vuln] if i == 0 else []}]}
                path = self.root / (digest[7:] + ".json")
                path.write_text(json.dumps(report))
                writer.writerow([image, digest, int(i == 0), 0])
                if i == 0:
                    self.report_path = path
                    self.finding = dict(image=image, image_id=digest, target=target, package_type="debian", cve=vuln["VulnerabilityID"], package="fixture", installed="1.2.3", severity="HIGH")
        (self.root / "images.txt").write_text("\n".join(sorted(policy.IMAGES)) + "\n")
        (self.root / "trivy-version.txt").write_text("Version: 0.77.0\n")
        policy.seal(self.root, "a" * 40)

    def approval(self, **changes):
        record = {**self.finding, "status": "APPROVED", "disposition": "NON_APPLICABLE", "advisory": "https://example.org/synthetic-fixture", "evidence": "synthetic test only", "controls": "synthetic control", "residual_risk": "synthetic risk", "approved_by": "MeghnaTomar17", "approval_ref": "https://github.com/MeghnaTomar17/meeting-summarizer-follow-up-ai-agent/issues/999999#issuecomment-123", "approved_on": "2026-12-22", "expires_on": "2027-01-21", **changes}
        self.approvals.write_text(json.dumps({"schema": 1, "exceptions": [record]}))
        ref = record["approval_ref"]
        self.proofs = {ref: {"html_url": ref, "id": 123, "user": {"login": "MeghnaTomar17"}, "author_association": "OWNER", "body": "Converra security exception approval sha256:" + policy.approval_digest([record]), "updated_at": record["approved_on"] + "T00:00:00Z"}}

    def run_policy(self):
        return policy.evaluate(self.root, self.approvals, None, TODAY, self.proofs)

    def test_no_exception_fails(self):
        self.assertEqual(self.run_policy()["status"], "FAIL")
        self.assertEqual(len(self.run_policy()["unresolved"]), 1)

    def test_exact_approved_exception_passes(self):
        self.approval()
        result = self.run_policy()
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(len(result["accepted"]), 1)
        self.assertEqual(result["raw_high_critical"], 1)

    def test_wrong_digest_version_target_severity_or_cve_fails(self):
        for changes in ({"image_id": "sha256:" + "b" * 64}, {"installed": "1.2.4"}, {"target": "different"}, {"severity": "CRITICAL"}, {"cve": "CVE-2026-99999"}):
            with self.subTest(changes=changes):
                self.approval(**changes)
                with self.assertRaisesRegex(ValueError, "stale or mismatched"):
                    self.run_policy()

    def test_pending_and_expired_fail(self):
        for changes in ({"status": "PROPOSED"}, {"approved_by": "someone-else"}, {"approved_on": "2026-11-22", "expires_on": "2026-12-21"}, {"expires_on": "2028-01-01"}):
            with self.subTest(changes=changes):
                self.approval(**changes)
                with self.assertRaises(ValueError):
                    self.run_policy()

    def test_forged_or_missing_owner_comment_fails(self):
        self.approval()
        saved = self.proofs
        self.proofs = {}
        with self.assertRaisesRegex(ValueError, "missing"):
            self.run_policy()
        self.proofs = saved
        next(iter(self.proofs.values()))["user"]["login"] = "not-owner"
        with self.assertRaisesRegex(ValueError, "identity"):
            self.run_policy()
        self.approval()
        next(iter(self.proofs.values()))["body"] = "I approve everything"
        with self.assertRaisesRegex(ValueError, "exact exception batch"):
            self.run_policy()

    def test_missing_report_fails(self):
        self.report_path.unlink()
        with self.assertRaises(OSError):
            self.run_policy()

    def test_tamper_fails(self):
        self.report_path.write_text(self.report_path.read_text() + "\n")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.run_policy()

    def test_missing_package_inventory_fails_even_if_counts_match(self):
        report = json.loads(self.report_path.read_text())
        report["Results"][0].pop("Packages")
        self.report_path.write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, "inventory"):
            policy.seal(self.root, "a" * 40)

    def test_new_finding_not_covered_by_existing_exception(self):
        self.approval()
        report = json.loads(self.report_path.read_text())
        new = dict(report["Results"][0]["Vulnerabilities"][0], VulnerabilityID="CVE-2026-12346", Severity="CRITICAL")
        report["Results"][0]["Vulnerabilities"].append(new)
        self.report_path.write_text(json.dumps(report))
        path = self.root / "counts.tsv"
        rows = path.read_text().splitlines()
        rows[1] = rows[1][:-1] + "1"
        path.write_text("\n".join(rows) + "\n")
        policy.seal(self.root, "a" * 40)
        result = self.run_policy()
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["unresolved"][0]["severity"], "CRITICAL")

    def test_stale_scan_fails(self):
        with self.assertRaisesRegex(ValueError, "stale"):
            policy.evaluate(self.root, self.approvals, None, date(2027, 1, 1))

    def test_runtime_evidence_sealed(self):
        evidence = self.root / "fixture.runtime-inventory.txt"
        evidence.write_text("original")
        policy.seal(self.root, "a" * 40)
        evidence.write_text("modified")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.run_policy()

    def test_release_archive_requires_all_exact_images(self):
        spec = importlib.util.spec_from_file_location("archive", Path(__file__).parents[1] / "verify-release-archive.py")
        archive = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(archive)
        release = self.root / "release"
        scans = release / "scans"
        scans.mkdir(parents=True)
        for name in ("images.txt", "counts.tsv", "trivy-version.txt", "scan-manifest.json"):
            shutil.copy(self.root / name, scans / name)
        for name in self.root.glob("*.json"):
            shutil.copy(name, scans / name.name)
        (release / "revision.txt").write_text("a" * 40)
        def write_archive(omit_last=False, tamper=False):
            with tarfile.open(release / "images.tar.gz", "w:gz") as tar:
                manifest = []
                def add(name, data):
                    info = tarfile.TarInfo(name); info.size = len(data)
                    tar.addfile(info, io.BytesIO(data))
                images = sorted(policy.IMAGES)
                for i, image in enumerate(images):
                    if omit_last and i == len(images) - 1:
                        continue
                    digest = hashlib.sha256(image.encode()).hexdigest()
                    config = "blobs/sha256/" + digest
                    add(config, b"tampered" if tamper and i == 0 else image.encode())
                    manifest.append({"Config":config, "RepoTags":[image], "Layers":[]})
                add("manifest.json", json.dumps(manifest).encode())
        write_archive()
        archive.verify(release, "a" * 40)
        archive.verify(release, "a" * 40, self.root)
        changed = json.loads(self.report_path.read_text())
        changed["Results"][0]["Vulnerabilities"][0]["FixedVersion"] = "1.2.4"
        self.report_path.write_text(json.dumps(changed))
        policy.seal(self.root, "a" * 40)
        with self.assertRaisesRegex(ValueError, "fix availability changed"):
            archive.verify(release, "a" * 40, self.root)
        write_archive(omit_last=True)
        with self.assertRaisesRegex(ValueError, "exactly the ten"):
            archive.verify(release, "a" * 40)
        write_archive(tamper=True)
        with self.assertRaisesRegex(ValueError, "config digest"):
            archive.verify(release, "a" * 40)

    def test_duplicate_approval_fails(self):
        self.approval()
        data = json.loads(self.approvals.read_text())
        data["exceptions"] *= 2
        self.approvals.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.run_policy()


if __name__ == "__main__":
    unittest.main()
