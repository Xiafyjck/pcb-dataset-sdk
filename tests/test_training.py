import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import subprocess
import tarfile
import unittest
import zipfile

from pcbdata.native import NativeProject, NativeFormatError
from pcbdata.training import TransitionDataset, ImageUnavailableError, NoEligibleSamplesError, project_split
from pcbdata.images import SourcePreviewImages, ImageManifest, PublishedImages


def block(kind, identifier, meta, extra=(), client="a"):
    records = [({"type": "DOCHEAD", "ticket": 0}, {"docType": kind, "uuid": identifier, "client": client}),
               ({"type": "META", "ticket": 1, "id": "META"}, meta), *extra]
    return b"".join((json.dumps(head) + "||" + json.dumps(data) + "|\n").encode() for head, data in records)


def project_bytes(path, *, coordinate=10):
    raw = (block("BOARD", "board", {"title": "Board"}) +
           block("SCH", "sch", {"title": "Schematic", "board": "board"}) +
           block("SCH_PAGE", "page", {"title": "P1", "schematic": "sch"}, [
               ({"type": "LINE", "ticket": 2, "id": "wire"}, {"startX": coordinate, "startY": 0, "endX": 20, "endY": 0})]) +
           block("PCB", "pcb", {"title": "PCB", "board": "board"}, [
               ({"type": "LINE", "ticket": 2, "id": "track"}, {"startX": coordinate, "startY": 0, "endX": 20, "endY": 0})]))
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("project2.json", '{"title":"Fixture"}')
        archive.writestr("project.epru", raw)
    return raw


class FakeArchive:
    def __init__(self, root):
        self.cache = root / "cache"
        self.release = {"release_id": "test-release"}
        self.reference = {"revision": "pinned-catalog"}
        self.paths = {}
        self.states = []
        for index in range(3):
            path = root / f"{index}.epro2"
            project_bytes(path, coordinate=10 + index)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.paths[digest] = path
            self.states.append({"version": f"r{index}", "parent": f"r{index-1}" if index else None,
                                "parent_recorded": True, "parent_conflict": False, "object_conflict": False,
                                "object_ids": [digest], "observations": [{"data": {}}]})

    def entities(self):
        return [{"id": "project"}]

    def history(self, project_id):
        return self.states

    def object_location(self, digest):
        if digest not in self.paths:
            raise FileNotFoundError(digest)
        return {"object_id": digest}

    def fetch_object(self, digest):
        return self.paths[digest]


class NativeTests(unittest.TestCase):
    def test_document_membership_and_source_fragments(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            raw = project_bytes(root / "project.epro2")
            native = NativeProject(root / "project.epro2", root / "cache")
            pages, pcbs = native.selected("schematic"), native.selected("pcb")
            self.assertEqual(len(pages), 1)
            self.assertEqual(len(pcbs), 1)
            self.assertEqual(native.board_id(pages[0]), native.board_id(pcbs[0]))
            self.assertIn(native.document_file(pages[0]).read_bytes(), raw)
            self.assertEqual(json.loads(native.document_json(pcbs[0]).read_text())["document_type"], "PCB")

    def test_clock_rule_tombstones_and_conflicting_source_values(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            before = block("PCB", "pcb", {"title": "old"}, client="b")
            winner = block("PCB", "pcb", {"title": "new"}, client="a") + b"\n  \n"
            deleted = block("PCB", "pcb", {"title": "new"}, [
                ({"type": "DELETE_DOC", "ticket": 2, "id": "DELETE_DOC"}, {"isDelete": True})])
            archive = root / "source.epro2"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("project.epru", before + winner + deleted)
            native = NativeProject(archive, root / "cache")
            self.assertEqual(native.documents[("PCB", "pcb")].title, "new")
            self.assertEqual(native.selected("pcb"), [])
            self.assertEqual(native.document_file(native.documents[("PCB", "pcb")]).read_bytes(), before + winner + deleted)
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("project.epru", winner + block("PCB", "pcb", {"title": "conflict"}, client="a"))
            with self.assertRaises(NativeFormatError):
                NativeProject(archive, root / "cache")


class TrainingTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("PCB_TEST_AGE"), "Set PCB_TEST_AGE for encrypted image tests")
    def test_pinned_images_decrypt_with_dataset_key_and_check_inner_manifest(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = FakeArchive(root)
            archive.age = os.environ["PCB_TEST_AGE"]
            archive.identity = root / "identity.txt"
            keygen = str(Path(archive.age).with_name("age-keygen"))
            subprocess.run([keygen, "-o", str(archive.identity)], check=True, capture_output=True)
            recipient = subprocess.check_output([keygen, "-y", str(archive.identity)], text=True).strip()
            png = io.BytesIO()
            Image.new("RGB", (4, 4), "blue").save(png, format="PNG")
            entry = {"project_object_id": archive.states[0]["object_ids"][0], "kind": "schematic",
                     "document_id": "page", "path": "images/test.png",
                     "sha256": hashlib.sha256(png.getvalue()).hexdigest()}
            manifest = json.dumps({"schema": "pcb-rendered-images/1", "images": [entry]}).encode()
            plain = root / "images.tar"
            with tarfile.open(plain, "w") as packed:
                for name, raw in [("images.json", manifest), ("images/test.png", png.getvalue())]:
                    member = tarfile.TarInfo(name)
                    member.size = len(raw)
                    packed.addfile(member, io.BytesIO(raw))
            cipher = root / "images.tar.age"
            subprocess.run([archive.age, "-r", recipient, "-o", str(cipher), str(plain)], check=True)
            reference = {"repo_id": "test/images", "revision": "immutable-image-commit", "path": "render.tar.age",
                         "bytes": cipher.stat().st_size, "sha256": hashlib.sha256(cipher.read_bytes()).hexdigest(),
                         "manifest_sha256": hashlib.sha256(manifest).hexdigest()}
            from unittest.mock import Mock
            archive.api = Mock()
            archive.api.download_file.return_value = cipher
            dataset = TransitionDataset(archive, images="available", renderer=PublishedImages(archive, reference))
            pair = next(iter(dataset))
            self.assertEqual(pair.before.schematics[0].image.getpixel((0, 0)), (0, 0, 255))
            self.assertEqual(pair.after.schematics[0].image_info["status"], "unavailable")
            self.assertEqual(archive.api.download_file.call_count, 1)
            self.assertEqual(archive.api.download_file.call_args.kwargs["revision"], reference["revision"])
            bad = PublishedImages(archive, dict(reference, manifest_sha256="0" * 64))
            with self.assertRaisesRegex(ValueError, "manifest checksum"):
                bad.image_for(pair.before, pair.before.schematics[0])

    def test_explicit_pairs_both_modalities_and_portable_export(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = FakeArchive(root)
            dataset = TransitionDataset(archive, images="none")
            pairs = list(dataset)
            self.assertEqual(len(pairs), 2)
            self.assertEqual(pairs[0].before.revision_id, "r0")
            self.assertEqual(pairs[0].after.revision_id, "r1")
            self.assertEqual(len(pairs[0].before.schematics), 1)
            self.assertEqual(len(pairs[0].after.pcbs), 1)
            self.assertEqual(len({pair.split for pair in pairs}), 1)
            self.assertEqual(pairs[0].before.boards[0]["pcb_ids"], ["pcb"])
            with self.assertRaises(ImageUnavailableError):
                _ = pairs[0].before.schematics[0].image_file
            output = dataset.export(root / "export", images="none")
            rows = [json.loads(line) for line in output.read_text().splitlines()]
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["schema"], "pcb-state-transition/1")
            for name in ("before", "after"):
                state = rows[0][name]
                self.assertTrue((output.parent / state["project_file"]).is_file())
                for doc in state["schematics"] + state["pcbs"]:
                    self.assertTrue((output.parent / doc["file"]).is_file())
                    self.assertTrue((output.parent / doc["data_file"]).is_file())

    def test_missing_parent_conflicts_and_noncanonical_excluded(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = FakeArchive(Path(folder))
            dataset = TransitionDataset(archive, images="none")
            archive.states[1]["parent_recorded"] = False
            self.assertEqual(len(list(dataset)), 1)
            archive.states[2]["parent_conflict"] = True
            self.assertEqual(list(dataset), [])
            archive.states[2]["parent_conflict"] = False
            archive.states[1]["observations"][0]["data"]["source_context"] = {"canonical_eligible": False}
            self.assertEqual(list(dataset), [])
            self.assertEqual(dataset.report["source_marked_noncanonical"], 1)

    def test_project_split_stable_and_preview_pin_packaged(self):
        self.assertEqual(project_split("project"), project_split("project"))
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(json.loads((root / "src/pcbdata/preview.json").read_text()),
                         json.loads((root / "releases/20261206-v1.preview.json").read_text()))

    def test_cycles_rejected_and_required_images_cannot_export_incomplete_samples(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = FakeArchive(root)
            dataset = TransitionDataset(archive)
            with self.assertRaises(NoEligibleSamplesError):
                dataset.export(root / "export")
            self.assertFalse((root / "export/samples.jsonl").exists())
            self.assertEqual(json.loads((root / "export/build.json").read_text())["state"], "empty")
            self.assertEqual(len((root / "export/exclusions.jsonl").read_text().splitlines()), 2)
            # A failed image build can be retried with an explicitly file-only view.
            dataset.export(root / "export", images="none")
            archive.states[0]["parent"] = "r1"
            self.assertEqual(list(dataset), [])
            self.assertGreater(dataset.report["cyclic_parent_relationship"], 0)

    def test_exact_gif_mapping_uses_json_pointer_not_revision_ordinal(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = FakeArchive(root)
            gif = root / "source.gif"
            Image.new("RGB", (4, 4), "red").save(gif, save_all=True,
                append_images=[Image.new("RGB", (4, 4), "blue")], duration=100, loop=0)
            gif_id = hashlib.sha256(gif.read_bytes()).hexdigest()
            frames = [{"version": row["version"], "index": 101 + i,
                       "design_sha256": row["object_ids"][0], "document": {"id": "pcb:pcb", "group": "pcb"}}
                      for i, row in enumerate(archive.states[:2])]
            mapping = root / "frames.json"
            mapping.write_text(json.dumps({"frames": frames, "frame_count": 2, "gif_sha256": gif_id}))
            mapping_id = hashlib.sha256(mapping.read_bytes()).hexdigest()
            archive.paths.update({gif_id: gif, mapping_id: mapping})
            archive.project = lambda _: {"facts": [{"kind": "frame", "metadata_object": mapping_id,
                "json_pointer": f"/frames/{i}", "data": dict(frame, gif_sha256=gif_id)} for i, frame in enumerate(frames)]}
            pair = next(iter(TransitionDataset(archive, renderer=SourcePreviewImages(), images="available")))
            self.assertEqual(pair.after.pcbs[0].image.getpixel((0, 0)), (0, 0, 255))
            self.assertEqual(pair.after.pcbs[0].image_info["frame_index"], 1)
            self.assertEqual(pair.after.schematics[0].image_info["status"], "unavailable")
            wrong_kind = dict(frames[1], document={"id": "page", "group": "pcb"}, gif_sha256=gif_id)
            archive.project = lambda _: {"facts": [{"kind": "frame", "metadata_object": mapping_id,
                "json_pointer": "/frames/1", "data": wrong_kind}]}
            other = next(iter(TransitionDataset(archive, renderer=SourcePreviewImages(), images="available")))
            self.assertEqual(other.after.schematics[0].image_info["status"], "unavailable")

    def test_both_image_modalities_export_and_wrong_state_image_not_reused(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = FakeArchive(root)
            image = root / "fixture.png"
            Image.new("RGB", (4, 4), "green").save(image)
            sha = hashlib.sha256(image.read_bytes()).hexdigest()
            entries = [{"project_object_id": state["object_ids"][0], "kind": kind, "document_id": doc,
                        "path": image.name, "sha256": sha, "renderer": {"name": "synthetic-unit-fixture", "version": "1"}}
                       for state in archive.states for kind, doc in [("schematic", "page"), ("pcb", "pcb")]]
            manifest = root / "images.json"
            manifest.write_text(json.dumps({"schema": "pcb-rendered-images/1", "images": entries}))
            provider = ImageManifest(manifest)
            dataset = TransitionDataset(archive, renderer=provider)
            # Synthetic fixtures are usable for diagnostics, never official training.
            with self.assertRaises(NoEligibleSamplesError):
                dataset.export(root / "strict")
            self.assertEqual(dataset.report["not_official_eda"], 2)
            output = dataset.export(root / "export", images="available")
            row = json.loads(output.read_text().splitlines()[0])
            for side in ("before", "after"):
                for kind in ("schematics", "pcbs"):
                    self.assertEqual(row[side][kind][0]["image"]["status"], "available")
                    self.assertTrue((output.parent / row[side][kind][0]["image"]["path"]).is_file())
            pair = next(dataset.iter_samples(images="available"))
            self.assertEqual(pair.before.schematics[0].image_file, image.resolve())
            del provider.entries[(pair.after.object_id, "schematic", "page")]
            self.assertEqual(pair.after.schematics[0].image_info["status"], "unavailable")

    def test_official_policy_excludes_only_incomplete_pairs_and_reports_each_document(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = FakeArchive(root)
            image = root / "fixture.png"
            Image.new("RGB", (4, 4), "green").save(image)
            sha = hashlib.sha256(image.read_bytes()).hexdigest()
            # This only exercises receipt validation, not real official rendering.
            entries = [{"project_object_id": state["object_ids"][0], "kind": kind, "document_id": doc,
                        "provider": "official-eda", "path": image.name, "sha256": sha,
                        "renderer": {"name": "lceda-pro", "version": "unit-test-fixture", "distribution_sha256": "0" * 64},
                        "render": {"status": "success", "method": "unit-test-only", "settings": {}}}
                       for state in archive.states[:2] for kind, doc in [("schematic", "page"), ("pcb", "pcb")]]
            manifest = root / "images.json"
            manifest.write_text(json.dumps({"schema": "pcb-rendered-images/1", "images": entries}))
            provider = ImageManifest(manifest)
            dataset = TransitionDataset(archive, renderer=provider)
            output = dataset.export(root / "export")
            self.assertEqual(len(output.read_text().splitlines()), 1)
            excluded = json.loads((output.parent / "exclusions.jsonl").read_text())
            self.assertEqual(excluded["after_revision"], "r2")
            self.assertEqual({item["kind"] for item in excluded["reasons"]}, {"schematic", "pcb"})
            self.assertEqual(dataset.report["excluded_samples"], 1)
            first = next(iter(dataset))
            del provider.entries[(first.after.object_id, "schematic", "page")]["renderer"]["distribution_sha256"]
            self.assertEqual(list(dataset), [])
            self.assertGreater(dataset.report["incomplete_official_render_receipt"], 0)
            # Asset corruption is an integrity failure, never an ordinary exclusion.
            image.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "checksum"):
                dataset.export(root / "corrupt-export")
            self.assertFalse((root / "corrupt-export/samples.jsonl").exists())
