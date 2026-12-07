import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import shutil
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch

from pcbdata.client import Dataset
from pcbdata.publisher import Publisher, retryable_readback
from pcbdata.relations import extract_relations, normalized_reference


class MemoryHub:
    def __init__(self):
        self.heads, self.commits = {}, {}
        self.sequence = 0
        self.corrupt = False
        self.corrupt_cipher = False
        self.missing_reads = 0
        self.read_errors = []
        self.reject_first_cipher_snapshot = False
        self.reject_all_cipher_snapshots = False
        self.unreadable_revisions = set()

    def _commit(self, repo, changes):
        snapshot = dict(self.heads.get(repo, {}))
        snapshot.update(changes)
        self.sequence += 1
        commit = f"{self.sequence:040x}"
        self.commits[(repo, commit)] = snapshot
        self.heads[repo] = snapshot
        return {"commit_id": commit}

    def upload_file(self, repo, repo_type, local, remote, **kwargs):
        return self._commit(repo, {remote: Path(local).read_bytes()})

    def upload_folder(self, repo, repo_type, folder, path_in_repo, allow_patterns=None, **kwargs):
        folder = Path(folder)
        return self._commit(repo, {path_in_repo + "/" + str(p.relative_to(folder)): p.read_bytes()
                                   for p in folder.rglob("*") if p.is_file() and
                                   (allow_patterns is None or str(p.relative_to(folder)) in allow_patterns)})

    def download_file(self, repo, repo_type, remote, revision=None, local_dir=None, cache_dir=None, **kwargs):
        if remote.endswith(".tar.age"):
            if self.reject_first_cipher_snapshot:
                self.unreadable_revisions.add(revision)
                self.reject_first_cipher_snapshot = False
            if revision in self.unreadable_revisions or self.reject_all_cipher_snapshots:
                error = RuntimeError("snapshot download failed")
                error.status_code = 400
                error.response_body = {"Code": 10020101009}
                raise error
        if self.read_errors:
            raise self.read_errors.pop(0)
        if self.missing_reads:
            self.missing_reads -= 1
            class NotYetVisible(Exception):
                status_code = 404
            raise NotYetVisible("New commit is not yet readable")
        snapshot = self.heads[repo] if revision in (None, "master") else self.commits[(repo, revision)]
        raw = snapshot[remote]
        if self.corrupt or (self.corrupt_cipher and remote.endswith(".tar.age")):
            raw = raw[:-1] + bytes([raw[-1] ^ 1])
        path = Path(local_dir or cache_dir) / repo.replace("/", "--") / (revision or "master") / remote
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return path


class ReferenceTests(unittest.TestCase):
    def test_only_specific_download_400_is_retryable(self):
        error = RuntimeError("download failed")
        error.status_code = 400
        error.response_body = {"Code": 10020101009}
        self.assertTrue(retryable_readback(error))
        error.response_body = {"Code": "invalid_parameter"}
        self.assertFalse(retryable_readback(error))
        error.status_code = 403
        error.response_body = {"Code": 10020101009}
        self.assertFalse(retryable_readback(error))
        self.assertFalse(retryable_readback(ValueError("hash mismatch")))

    def test_public_asset_reference(self):
        self.assertEqual(normalized_reference("content/project/id/manifest.json", "../../../assets/a/file.zip"),
                         "assets/a/file.zip")
        self.assertEqual(normalized_reference("content/project/id/manifest.json", "assets/a/file.zip"),
                         "assets/a/file.zip")
        self.assertIsNone(normalized_reference("metadata.json", "../../escape"))

    def test_increment_range_preserves_unresolved_identity_and_eligibility(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = "increment/01234567/range.json"
            target = root / path; target.parent.mkdir(parents=True)
            raw = json.dumps({"canonical_eligible": False, "revisions": [
                {"version": "r32", "parent": "r31", "index": 32, "design": "design/0032-r32.epro2"}]}).encode()
            target.write_bytes(raw)
            inventory = [{"source_path": path, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}]
            row = {"dataset": "source", "version": 1, "path": "v.tar.age", "sha256": "x", "lane": "v3"}
            facts, issues = extract_relations(root, inventory, row)
            self.assertEqual(len(facts), 1)
            self.assertIsNone(facts[0]["entity_id"])
            self.assertEqual(facts[0]["case_alias"], "01234567")
            self.assertFalse(facts[0]["data"]["source_context"]["canonical_eligible"])
            self.assertEqual(facts[0]["data"]["parent"], "r31")
            self.assertFalse(issues)


@unittest.skipUnless(os.environ.get("PCB_TEST_AGE"), "Set PCB_TEST_AGE to the verified age executable")
class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.age = os.environ["PCB_TEST_AGE"]
        self.old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = str(Path(self.age).parent) + os.pathsep + self.old_path
        self.identity, self.recipient = self.root / "identity.txt", self.root / "recipient.txt"
        keygen = str(Path(self.age).with_name("age-keygen"))
        subprocess.run([keygen, "-o", str(self.identity)], check=True, capture_output=True)
        self.recipient.write_bytes(subprocess.check_output([keygen, "-y", str(self.identity)]))
        self.project_id, alias = "a" * 32, "01234567"
        self.design = b"untouched source bytes\x00\xff"
        design_hash = hashlib.sha256(self.design).hexdigest()
        # No parent for r2: the exporter must not manufacture r1 -> r2.
        metadata = {"project": {"uuid": self.project_id, "name": "<test> 工程"}, "revisions": [
            {"version": "r1", "parent": None, "index": 1, "design": "design/1.epro2", "design_sha256": design_hash},
            {"version": "r2", "index": 2, "design": "design/2.epro2", "design_sha256": design_hash}]}
        self.metadata_bytes = json.dumps(metadata, ensure_ascii=False, indent=3).encode() + b"\n"
        self.entries = [(f"complete/{alias}/revisions.json", self.metadata_bytes),
                        (f"complete/{alias}/design/1.epro2", self.design),
                        (f"complete/{alias}/design/2.epro2", self.design)]
        archive = self.root / "source.tar"
        with tarfile.open(archive, "w") as tar:
            for name, raw in self.entries:
                member = tarfile.TarInfo(name); member.size = len(raw); member.mtime = 456
                tar.addfile(member, io.BytesIO(raw))
        self.cipher = self.root / "sample.tar.age"
        subprocess.run([self.age, "-R", str(self.recipient), "-o", str(self.cipher), str(archive)], check=True)
        raw = self.cipher.read_bytes()
        self.row = {"dataset": "test-source", "version": 1, "path": self.cipher.name,
                    "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw), "lane": "v3"}
        self.hub = MemoryHub()
        self.publisher = Publisher(self.root / "run", self.root, self.recipient, self.identity, api=self.hub)

    def tearDown(self):
        self.publisher.catalog.close()
        os.environ["PATH"] = self.old_path
        self.temporary.cleanup()

    def test_roundtrip_alias_history_provenance_and_resume(self):
        self.publisher.process(self.row, self.cipher)
        stats = self.publisher.catalog.statistics()
        self.assertEqual(stats["objects"], 2)
        self.assertEqual(stats["occurrences"], 3)
        self.assertEqual(stats["occurrence_plaintext_bytes"], len(self.metadata_bytes) + 2 * len(self.design))
        self.assertTrue(self.publisher.catalog.completed(self.row))
        before = self.hub.sequence
        self.publisher.process(self.row, self.cipher)
        self.assertEqual(self.hub.sequence, before)
        self.publisher.export_release(expected=1)
        dataset = Dataset(cache_dir=self.root / "reader", identity=self.identity, age=self.age, api=self.hub)
        self.assertEqual(dataset.entities()[0]["id"], self.project_id)
        history = dataset.history(self.project_id)
        self.assertEqual(len(history), 2)
        self.assertTrue(history[0]["parent_recorded"])
        self.assertFalse(history[1]["parent_recorded"])
        restored = dataset.fetch_revision(self.project_id, "r2", self.root / "result.epro2")
        self.assertEqual(restored.read_bytes(), self.design)
        original_metadata = dataset.fetch_object(hashlib.sha256(self.metadata_bytes).hexdigest())
        self.assertEqual(original_metadata.read_bytes(), self.metadata_bytes)
        for occurrence in dataset.project(self.project_id)["occurrences"]:
            self.assertEqual(occurrence["tar_metadata"]["mtime"], 456)
        pin = f"{self.hub.sequence:040x}"
        self.hub._commit("Mask2X/pcb-raw-materials", {"releases/20261206-v1.json": b'{"state":"building"}'})
        pinned = Dataset(cache_dir=self.root / "pinned-reader", api=self.hub, release_revision=pin)
        self.assertEqual(pinned.entities()[0]["id"], self.project_id)

    def test_bad_readback_never_marks_source_complete(self):
        self.hub.corrupt = True
        with self.assertRaises(ValueError):
            self.publisher.process(self.row, self.cipher)
        self.assertFalse(self.publisher.catalog.completed(self.row))
        self.assertTrue(list((self.publisher.work / "volumes").rglob("*.epro2")))

    def test_new_commit_visibility_retry_still_verifies_bytes(self):
        previous = os.environ.get("PCB_READBACK_RETRY_BASE_SECONDS")
        os.environ["PCB_READBACK_RETRY_BASE_SECONDS"] = "0.05"
        try:
            self.hub.missing_reads = 1
            self.publisher.process(self.row, self.cipher)
            self.assertTrue(self.publisher.catalog.completed(self.row))
            self.assertEqual(self.hub.missing_reads, 0)
        finally:
            if previous is None:
                os.environ.pop("PCB_READBACK_RETRY_BASE_SECONDS", None)
            else:
                os.environ["PCB_READBACK_RETRY_BASE_SECONDS"] = previous

    def test_download_business_error_400_retries_until_verified(self):
        previous = os.environ.get("PCB_READBACK_RETRY_BASE_SECONDS")
        os.environ["PCB_READBACK_RETRY_BASE_SECONDS"] = "0.05"
        try:
            error = RuntimeError("download failed")
            error.status_code = 400
            error.response_body = {"Code": 10020101009}
            self.hub.read_errors = [error]
            self.publisher.process(self.row, self.cipher)
            self.assertTrue(self.publisher.catalog.completed(self.row))
            self.assertFalse(self.hub.read_errors)
        finally:
            if previous is None:
                os.environ.pop("PCB_READBACK_RETRY_BASE_SECONDS", None)
            else:
                os.environ["PCB_READBACK_RETRY_BASE_SECONDS"] = previous

    def test_unreadable_snapshot_replaced_only_after_full_verification(self):
        self.hub.reject_first_cipher_snapshot = True
        with patch.dict(os.environ, {"PCB_PACKAGE_SNAPSHOT_TIMEOUT": "0"}):
            self.publisher.process(self.row, self.cipher)
        self.assertTrue(self.publisher.catalog.completed(self.row))
        locators = self.publisher.catalog.volume_document(self.row)["objects"]
        self.assertTrue(locators)
        for locator in locators:
            self.assertNotIn(locator["revision"], self.hub.unreadable_revisions)
            published = self.hub.commits[(locator["repo_id"], locator["revision"])][locator["path"]]
            self.assertEqual(hashlib.sha256(published).hexdigest(), locator["cipher_sha256"])
            for bad_revision in self.hub.unreadable_revisions:
                self.assertEqual(published, self.hub.commits[(locator["repo_id"], bad_revision)][locator["path"]])

    def test_snapshot_refresh_is_bounded_and_preserves_unverified_data(self):
        self.hub.reject_all_cipher_snapshots = True
        with patch.dict(os.environ, {"PCB_PACKAGE_SNAPSHOT_TIMEOUT": "0", "PCB_READBACK_SNAPSHOT_ATTEMPTS": "2"}):
            with self.assertRaises(RuntimeError):
                self.publisher.process(self.row, self.cipher)
        self.assertFalse(self.publisher.catalog.completed(self.row))
        self.assertEqual(self.hub.sequence, 3)  # One blob commit and two snapshot seals.
        self.assertTrue(list((self.publisher.work / "packages").rglob("*.tar.age")))
        self.assertTrue(list((self.publisher.work / "volumes").rglob("*.epro2")))

    def test_multiple_packages_resume_after_cipher_readback_failure(self):
        previous = os.environ.get("PCB_SHARD_BYTES")
        os.environ["PCB_SHARD_BYTES"] = "32"
        try:
            self.hub.corrupt_cipher = True
            with self.assertRaises(ValueError):
                self.publisher.process(self.row, self.cipher)
            self.assertFalse(self.publisher.catalog.completed(self.row))
            before = {path: raw for files in self.hub.heads.values() for path, raw in files.items()
                      if path.endswith(".tar.age")}
            self.assertGreater(len(before), 1)
            self.hub.corrupt_cipher = False
            self.publisher.process(self.row, self.cipher)
            self.assertTrue(self.publisher.catalog.completed(self.row))
            after = {path: raw for files in self.hub.heads.values() for path, raw in files.items()
                     if path.endswith(".tar.age")}
            self.assertEqual(before, after)
            self.assertEqual(self.publisher.catalog.statistics()["occurrences"], 3)
        finally:
            if previous is None:
                os.environ.pop("PCB_SHARD_BYTES", None)
            else:
                os.environ["PCB_SHARD_BYTES"] = previous

    def test_source_cycle_recovers_visibility_without_changing_ciphertext(self):
        self.hub.reject_all_cipher_snapshots = True
        originals = {}
        attempts = []
        def process():
            attempts.append(True)
            return self.publisher.process(self.row, self.cipher)
        def become_visible(_delay):
            originals.update({path: raw for files in self.hub.heads.values() for path, raw in files.items()
                              if path.endswith('.tar.age')})
            self.assertFalse(self.publisher.catalog.completed(self.row))
            self.hub.reject_all_cipher_snapshots = False
        with patch.dict(os.environ, {'PCB_PACKAGE_SNAPSHOT_TIMEOUT': '0', 'PCB_READBACK_SNAPSHOT_ATTEMPTS': '1',
                                     'PCB_SOURCE_RETRY_BASE_SECONDS': '0'}), patch('pcbdata.publisher.time.sleep', side_effect=become_visible):
            self.publisher.retry_source_operation(self.row, 'publish', process)
        self.assertEqual(len(attempts), 2)
        self.assertTrue(self.publisher.catalog.completed(self.row))
        current = {path: raw for files in self.hub.heads.values() for path, raw in files.items() if path.endswith('.tar.age')}
        self.assertEqual(originals, current)

    def test_preparation_overlaps_publication_without_catalog_writer_races(self):
        second = dict(self.row, path="second.tar.age")
        publishing = threading.Event()
        next_prepared = threading.Event()
        original_prepare, original_process = self.publisher.prepare, self.publisher.process
        main_thread = threading.get_ident()

        def prepare(row, cipher):
            self.assertNotEqual(threading.get_ident(), main_thread)
            if row == second:
                self.assertTrue(publishing.wait(timeout=5))
            result = original_prepare(row, cipher)
            if row == second:
                next_prepared.set()
            return result

        def process(row, cipher, prepared=None):
            self.assertEqual(threading.get_ident(), main_thread)
            if row == self.row:
                publishing.set()
                self.assertTrue(next_prepared.wait(timeout=5))
            return original_process(row, cipher, prepared)

        with patch("pcbdata.publisher.source_volumes", return_value=[self.row, second]), \
                patch("pcbdata.publisher.fetch_source", return_value=self.cipher), \
                patch.object(self.publisher, "prepare", side_effect=prepare), \
                patch.object(self.publisher, "process", side_effect=process):
            release = self.publisher.run(workers=2)
        self.assertEqual(release["state"], "complete")
        self.assertEqual(release["statistics"]["completed_volumes"], 2)
        self.assertEqual(release["statistics"]["objects"], 2)
        self.assertEqual(release["statistics"]["occurrences"], 6)
        self.assertEqual(release["statistics"]["occurrence_plaintext_bytes"],
                         2 * (len(self.metadata_bytes) + 2 * len(self.design)))

    def test_lost_ephemeral_staging_rebuilt_from_retained_source(self):
        self.publisher.catalog.close()
        self.publisher = Publisher(self.root / "run", self.root, self.recipient, self.identity,
                                   api=self.hub, staging_dir=self.root / "fast-disk")
        prepared = self.publisher.prepare(self.row, self.cipher)
        self.assertTrue(prepared["unpacked"].is_relative_to(self.root / "fast-disk"))
        self.publisher.catalog.ingest(self.row, prepared["unpacked"], prepared["inventory"],
                                      prepared["facts"], prepared["issues"])
        shutil.rmtree(prepared["unpacked"])
        self.publisher.process(self.row, self.cipher)
        self.assertTrue(self.publisher.catalog.completed(self.row))
        self.assertEqual(self.publisher.catalog.statistics()["occurrences"], 3)
        self.assertFalse(prepared["unpacked"].exists())
        self.assertTrue((prepared["folder"] / "inventory.json").exists())
        self.assertTrue(self.cipher.exists())
        self.publisher.export_release(expected=1)
        dataset = Dataset(cache_dir=self.root / "rebuilt-reader", identity=self.identity, age=self.age, api=self.hub)
        self.assertEqual(dataset.fetch_revision(self.project_id, "r2", self.root / "restored.epro2").read_bytes(), self.design)


if __name__ == "__main__":
    unittest.main()
