"""Research-facing (schematics, PCBs) -> (schematics, PCBs) samples."""
from collections import Counter
import copy
from dataclasses import dataclass, field
from functools import cached_property
import hashlib
from importlib.resources import files
import json
from pathlib import Path
import shutil

from .client import Dataset
from .native import NativeProject
from .relations import digest_id
from .images import official_image_issue


class ImageUnavailableError(RuntimeError):
    """A document has no verified image from the selected image provider."""


class NoEligibleSamplesError(ValueError):
    """Filtering completed, but no samples qualify; see build/exclusions reports."""


def project_split(project_id, seed="pcb-state-transition-v1"):
    bucket = int(hashlib.sha256((seed + "\0" + project_id).encode()).hexdigest()[:8], 16) % 10000
    return "train" if bucket < 8000 else "validation" if bucket < 9000 else "test"


@dataclass
class DesignDocument:
    state: "EngineeringState" = field(repr=False)
    native: object = field(repr=False)

    @property
    def id(self):
        return self.native.id

    @property
    def kind(self):
        return "schematic" if self.native.doc_type == "SCH_PAGE" else "pcb"

    @property
    def title(self):
        return self.native.title

    @property
    def board_id(self):
        return self.state.native.board_id(self.native)

    @property
    def schematic_id(self):
        return self.native.meta.get("schematic") if self.kind == "schematic" else None

    @property
    def file(self):
        return self.state.native.document_file(self.native)

    @property
    def data_file(self):
        return self.state.native.document_json(self.native)

    @property
    def data(self):
        return self.native.data

    @property
    def image_info(self):
        if self.state.owner.renderer is None:
            return {"status": "unavailable", "reason": "No image provider configured"}
        result = self.state.owner.renderer.image_for(self.state, self)
        if not isinstance(result, dict) or result.get("status") != "available":
            return result or {"status": "unavailable", "reason": "Renderer returned no image"}
        if not Path(result["path"]).is_file():
            return dict(result, status="unavailable", reason="Render asset is missing")
        from .source import sha256_file
        if result.get("sha256") != sha256_file(result["path"]):
            raise ValueError("Image provider must supply the matching image SHA-256")
        from PIL import Image
        with Image.open(result["path"]) as image:
            if image.format != "PNG":
                raise ValueError("Image provider must supply a PNG")
            image.verify()
        return copy.deepcopy(result)

    @property
    def image_file(self):
        info = self.image_info
        if info.get("status") != "available":
            raise ImageUnavailableError(f"{self.kind} {self.id}: {info.get('reason', 'No verified image')}")
        return Path(info["path"])

    @property
    def image(self):
        from PIL import Image
        with Image.open(self.image_file) as image:
            return image.convert("RGB")

    def record(self, images="none"):
        result = {"document_id": self.id, "kind": self.kind, "title": self.title,
                  "board_id": self.board_id, "schematic_id": self.schematic_id,
                  "file": str(self.file), "file_format": "epru-document-log",
                  "data_file": str(self.data_file), "data_schema": "easyeda-v3-records/1",
                  "source_blocks": self.native.source_blocks, "image": {"status": "not_requested"}}
        if images != "none":
            result["image"] = copy.deepcopy(self.image_info)
            if images == "required":
                issue = official_image_issue(result["image"], self.state, self)
                if issue:
                    raise ImageUnavailableError(f"{self.kind} {self.id}: {issue}")
        return result


@dataclass
class EngineeringState:
    owner: "TransitionDataset" = field(repr=False)
    project_id: str
    revision_id: str
    object_id: str
    observations: list = field(repr=False)

    @cached_property
    def project_file(self):
        return self.owner.archive.fetch_object(self.object_id)

    @cached_property
    def native(self):
        return NativeProject(self.project_file, self.owner.archive.cache / "native" / self.object_id)

    @cached_property
    def schematics(self):
        return [DesignDocument(self, doc) for doc in self.native.selected("schematic")]

    @cached_property
    def pcbs(self):
        return [DesignDocument(self, doc) for doc in self.native.selected("pcb")]

    @property
    def boards(self):
        return [{"board_id": doc.id, "title": doc.title,
                 "schematic_page_ids": [item.id for item in self.schematics if item.board_id == doc.id],
                 "pcb_ids": [item.id for item in self.pcbs if item.board_id == doc.id]}
                for doc in self.native.documents.values() if doc.doc_type == "BOARD" and self.native.active(doc)]

    def record(self, images="none"):
        return {"revision_id": self.revision_id, "project_object_id": self.object_id,
                "project_file": str(self.project_file), "project_format": "epro2",
                "schematics": [doc.record(images) for doc in self.schematics],
                "pcbs": [doc.record(images) for doc in self.pcbs], "boards": self.boards,
                "source_document_counts": self.native.document_type_counts,
                "deleted_document_ids": [doc.id for doc in self.native.documents.values() if doc.deleted]}


@dataclass
class TrainingPair:
    sample_id: str
    project_id: str
    split: str
    before: EngineeringState
    after: EngineeringState

    def record(self, images="none"):
        if images not in ("none", "available", "required"):
            raise ValueError("images must be none, available or required")
        before, after = self.before.record(images), self.after.record(images)
        return {"schema": "pcb-state-transition/1", "task": "next_engineering_state",
                "sample_id": self.sample_id, "project_id": self.project_id, "split": self.split,
                "before": before, "after": after,
                "quality": {"both_modalities_present": all(state["schematics"] and state["pcbs"] for state in (before, after)),
                            "project_bytes_unchanged": self.before.object_id == self.after.object_id,
                            "official_images_required": images == "required",
                            "all_images_available": all(state["schematics"] and state["pcbs"] and
                                all(doc["image"]["status"] == "available" for doc in state["schematics"] + state["pcbs"])
                                for state in (before, after))},
                "provenance": {"release_id": self.before.owner.archive.release["release_id"],
                               "catalog_revision": self.before.owner.archive.reference["revision"],
                               "parent_is_explicit": True,
                               "before_observations": self.before.observations,
                               "after_observations": self.after.observations}}


class TransitionDataset:
    """Lazy project-state pairs, not an editing-action or model-token dataset."""
    def __init__(self, archive, *, split="all", project_ids=None, renderer=None,
                 seed="pcb-state-transition-v1", require_both_modalities=True, images="required"):
        if split not in ("all", "train", "validation", "test"):
            raise ValueError("Unknown split")
        self.archive, self.split, self.renderer = archive, split, renderer
        self.project_ids = ({project_ids} if isinstance(project_ids, str) else set(project_ids)) if project_ids is not None else None
        self.seed, self.require_both_modalities = seed, require_both_modalities
        if images not in ("none", "available", "required"):
            raise ValueError("images must be none, available or required")
        self.images = images
        self.report = Counter()

    def _pairs(self):
        for project in self.archive.entities():
            project_id = project["id"]
            assigned_split = project_split(project_id, self.seed)
            if self.project_ids is not None and project_id not in self.project_ids:
                continue
            if self.split != "all" and assigned_split != self.split:
                continue
            history = {row["version"]: row for row in self.archive.history(project_id)}
            visited, cyclic = set(), set()
            for origin in history:
                current, path, positions = origin, [], {}
                while current in history and current not in visited:
                    if current in positions:
                        cyclic.update(path[positions[current]:])
                        break
                    positions[current] = len(path)
                    path.append(current)
                    node = history[current]
                    current = node["parent"] if node["parent_recorded"] and not node["parent_conflict"] else None
                visited.update(path)
            for revision_id, after in history.items():
                if revision_id in cyclic or after["parent"] in cyclic:
                    self.report["cyclic_parent_relationship"] += 1
                    continue
                if after["parent_conflict"]:
                    self.report["conflicting_parent"] += 1
                    continue
                if not after["parent_recorded"] or not after["parent"]:
                    self.report["root_or_unknown_parent"] += 1
                    continue
                before = history.get(after["parent"])
                if before is None:
                    self.report["parent_not_in_release"] += 1
                    continue
                if after["parent"] == revision_id:
                    self.report["self_parent"] += 1
                    continue
                if any(len(state["object_ids"]) != 1 or state["object_conflict"] for state in (before, after)):
                    self.report["missing_or_conflicting_design"] += 1
                    continue
                if any(obs["data"].get("source_context", {}).get("canonical_eligible") is False
                       for state in (before, after) for obs in state["observations"]):
                    self.report["source_marked_noncanonical"] += 1
                    continue
                try:
                    for state in (before, after):
                        self.archive.object_location(state["object_ids"][0])
                except FileNotFoundError:
                    self.report["design_not_in_release"] += 1
                    continue
                sample_id = digest_id("pcb-state-transition/1", project_id, before["version"], revision_id,
                                      before["object_ids"][0], after["object_ids"][0])
                left = EngineeringState(self, project_id, before["version"], before["object_ids"][0], before["observations"])
                right = EngineeringState(self, project_id, revision_id, after["object_ids"][0], after["observations"])
                yield TrainingPair(sample_id, project_id, assigned_split, left, right)

    def __iter__(self):
        return self.iter_samples()

    def iter_samples(self, *, images=None, on_exclusion=None):
        """Stream samples; optionally stream detailed exclusions to a callback."""
        images = self.images if images is None else images
        if images not in ("none", "available", "required"):
            raise ValueError("images must be none, available or required")
        self.report.clear()
        for pair in self._pairs():
            self.report["candidate_pairs"] += 1
            reasons = []
            if (self.require_both_modalities or images == "required") and any(not state.schematics or not state.pcbs
                                                   for state in (pair.before, pair.after)):
                reasons.append({"reason": "missing_schematic_or_pcb"})
            if images == "required":
                for side in ("before", "after"):
                    state = getattr(pair, side)
                    for doc in state.schematics + state.pcbs:
                        info = doc.image_info
                        issue = official_image_issue(info, state, doc)
                        if issue:
                            reasons.append({"side": side, "revision_id": state.revision_id,
                                "project_object_id": state.object_id, "kind": doc.kind,
                                "document_id": doc.id, "reason": issue,
                                "detail": info.get("reason")})
            if reasons:
                self.report["excluded_samples"] += 1
                for reason in {item["reason"] for item in reasons}:
                    self.report[reason] += 1
                if on_exclusion:
                    on_exclusion({"sample_id": pair.sample_id, "project_id": pair.project_id,
                                  "before_revision": pair.before.revision_id,
                                  "after_revision": pair.after.revision_id, "reasons": reasons})
                continue
            self.report["samples"] += 1
            yield pair

    def export(self, destination, *, images=None):
        """Write portable JSONL + original files + structured records + images."""
        images = self.images if images is None else images
        if images not in ("none", "available", "required"):
            raise ValueError("images must be none, available or required")
        destination = Path(destination)
        destination.mkdir(parents=True, exist_ok=True)
        output = destination / "samples.jsonl"
        if output.exists():
            raise FileExistsError(output)

        def copy_asset(path, category, suffix):
            path = Path(path)
            from .source import sha256_file
            digest = sha256_file(path)
            target = destination / category / (digest + suffix)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                if sha256_file(target) != digest:
                    raise ValueError("Existing export asset changed")
            else:
                with path.open("rb") as source, target.open("xb") as handle:
                    shutil.copyfileobj(source, handle, 4 * 1024 * 1024)
            return str(target.relative_to(destination))

        count = 0
        coverage = {kind: {"documents": 0, "images": 0} for kind in ("schematics", "pcbs")}
        temporary = destination / "samples.jsonl.partial"
        from . import __version__
        def build(state, **extra):
            return {"schema": "pcb-state-transition/1", "state": state,
                "samples": count, "images": images, "split": self.split, "split_seed": self.seed,
                "release_id": self.archive.release["release_id"], "catalog_revision": self.archive.reference["revision"],
                "sdk_version": __version__, "image_coverage": coverage,
                "official_multimodal_training": images == "required" and count > 0 and state == "complete",
                "exclusions": "exclusions.jsonl", "report": dict(self.report), **extra}
        try:
            with temporary.open("x") as stream, (destination / "exclusions.jsonl").open("w") as excluded:
                def record_exclusion(row):
                    excluded.write(json.dumps(row, ensure_ascii=False) + "\n")
                for pair in self.iter_samples(images=images, on_exclusion=record_exclusion):
                    row = pair.record(images)
                    for name in ("before", "after"):
                        state = row[name]
                        for kind in coverage:
                            coverage[kind]["documents"] += len(state[kind])
                            coverage[kind]["images"] += sum(doc["image"]["status"] == "available" for doc in state[kind])
                        from .source import sha256_file
                        if sha256_file(state["project_file"]) != state["project_object_id"]:
                            raise ValueError("Original project bytes changed before training export")
                        state["project_file"] = copy_asset(state["project_file"], "projects", ".epro2")
                        for doc in state["schematics"] + state["pcbs"]:
                            doc["file"] = copy_asset(doc["file"], "documents", ".epru")
                            doc["data_file"] = copy_asset(doc["data_file"], "records", ".json")
                            if doc.get("image", {}).get("status") == "available":
                                doc["image"]["path"] = copy_asset(doc["image"]["path"], "images", ".png")
                    stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                    count += 1
            if not count:
                raise NoEligibleSamplesError("No eligible training samples; inspect build.json and exclusions.jsonl")
        except BaseException as error:
            temporary.unlink(missing_ok=True)
            (destination / "build.json").write_text(json.dumps(build(
                "empty" if isinstance(error, NoEligibleSamplesError) else "failed", error_type=type(error).__name__),
                ensure_ascii=False, indent=2))
            raise
        temporary.replace(output)
        (destination / "build.json").write_text(json.dumps(build("complete"), ensure_ascii=False, indent=2))
        return output


def load_dataset(release="preview", *, identity=None, cache_dir=None, age="age", split="all",
                 renderer=None, images="required", project_ids=None, api=None, release_revision="master",
                 allow_incomplete=False, expected_release_sha256=None, **kwargs):
    """Load state pairs; default requires official image receipts for every document.

    Use images='none' for file/record inspection, or 'available' for diagnostics.
    No approximate image or unknown source preview qualifies as official.
    """
    if release == "preview":
        lock = json.loads(files("pcbdata").joinpath("preview.json").read_text())
        if release_revision not in ("master", lock["revision"]):
            raise ValueError("The preview uses its bundled fixed revision")
        archive = Dataset(lock["release_id"], identity=identity, cache_dir=cache_dir, age=age, api=api,
                          allow_incomplete=True, release_revision=lock["revision"],
                          expected_release_sha256=lock["sha256"])
    else:
        archive = Dataset(release, identity=identity, cache_dir=cache_dir, age=age, api=api,
                          release_revision=release_revision, allow_incomplete=allow_incomplete,
                          expected_release_sha256=expected_release_sha256)
    image_reference = lock.get("rendered_images") if release == "preview" else archive.release.get("rendered_images")
    if renderer is None and images != "none" and image_reference:
        from .images import PublishedImages
        renderer = PublishedImages(archive, image_reference)
    return TransitionDataset(archive, split=split, renderer=renderer, images=images, project_ids=project_ids, **kwargs)
