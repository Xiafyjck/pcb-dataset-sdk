"""Verified image assets. Source previews are not schematic/PCB re-rendering."""
import hashlib
import json
from pathlib import Path
import re


def official_image_issue(info, state, document):
    """Check a publisher's render receipt, not the authenticity of its assertions."""
    if info.get("status") != "available":
        return "image_unavailable"
    if info.get("provider") != "official-eda":
        return "not_official_eda"
    if (info.get("project_object_id"), info.get("kind"), info.get("document_id")) != (
            state.object_id, document.kind, document.id):
        return "render_identity_mismatch"
    renderer, render = info.get("renderer", {}), info.get("render", {})
    if (renderer.get("name") not in ("easyeda-pro", "lceda-pro")
            or not renderer.get("version")
            or not re.fullmatch(r"[0-9a-f]{64}", renderer.get("distribution_sha256", ""))
            or render.get("status") != "success" or not render.get("method")
            or not isinstance(render.get("settings"), dict)):
        return "incomplete_official_render_receipt"
    return None


class SourcePreviewImages:
    """Extract a frame only when source metadata names the exact revision/document."""
    def __init__(self):
        self._projects = {}
        self._results = {}

    def image_for(self, state, document):
        archive = state.owner.archive
        project_key = (archive.reference["revision"], state.project_id)
        key = (*project_key, state.revision_id, state.object_id, document.kind, document.id)
        if key in self._results:
            return dict(self._results[key])
        if project_key not in self._projects:
            self._projects[project_key] = archive.project(state.project_id)
        candidates = {}
        for fact in self._projects[project_key]["facts"]:
            if fact["kind"] != "frame":
                continue
            data = fact["data"]
            native = data.get("document") or {}
            source_id = native.get("id", "") if isinstance(native, dict) else ""
            group = str(native.get("group", "")).lower() if isinstance(native, dict) else ""
            expected_groups = {"pcb"} if document.kind == "pcb" else {"sch", "schematic", "sch_page"}
            if group and group not in expected_groups:
                continue
            if source_id == document.id and group not in expected_groups:
                continue
            permitted_ids = {document.id, f"pcb:{document.id}"} if document.kind == "pcb" else {
                document.id, f"sch:{document.id}", f"sch_page:{document.id}"}
            if (data.get("version") == state.revision_id and data.get("design_sha256") == state.object_id
                    and source_id in permitted_ids and data.get("gif_sha256")):
                match = re.fullmatch(r"/frames/(0|[1-9][0-9]*)", fact["json_pointer"])
                if match:
                    candidates[(fact["metadata_object"], int(match.group(1)), data["gif_sha256"])] = fact
        if not candidates:
            return {"status": "unavailable", "reason": "No source preview for this exact revision and document",
                    "provider": "source-preview"}
        from PIL import Image, __version__ as pillow_version
        metadata_id, index, gif_id = sorted(candidates)[0]
        fact = candidates[(metadata_id, index, gif_id)]
        metadata = json.loads(archive.fetch_object(metadata_id).read_bytes())
        frames = metadata["frames"]
        if metadata.get("frame_count", len(frames)) != len(frames) or index >= len(frames):
            raise ValueError("Source GIF frame mapping has an inconsistent frame count")
        frame = frames[index]
        if (metadata.get("gif_sha256") != gif_id or frame.get("version") != state.revision_id
                or frame.get("design_sha256") != state.object_id or frame.get("document") != fact["data"].get("document")):
            raise ValueError("Source frame metadata does not match the requested state/document")
        gif = archive.fetch_object(gif_id)
        target = archive.cache / "images" / "source-preview" / gif_id / f"{index:06d}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(gif) as image:
            if image.n_frames != len(frames):
                raise ValueError("GIF frames and source mapping differ; frame order will not be guessed")
            image.seek(index)
            image.convert("RGB").save(target, format="PNG")
        result = {"status": "available", "provider": "source-preview", "path": str(target),
                  "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                  "gif_object_id": gif_id, "frame_index": index,
                  "mapping_object_id": metadata_id, "json_pointer": fact["json_pointer"],
                  "decoder": "Pillow/" + pillow_version,
                  "document_fit": metadata.get("document_fit"), "source_viewer_sha256": metadata.get("viewer_sha256"),
                  "alternative_source_views": len(candidates)}
        self._results[key] = result
        return dict(result)


class ImageManifest:
    """Use pre-rendered images with exact project-state and document identities."""
    def __init__(self, path):
        self.path = Path(path)
        payload = json.loads(self.path.read_text())
        if payload.get("schema") != "pcb-rendered-images/1":
            raise ValueError("Unknown image manifest schema")
        self.entries = {}
        for entry in payload["images"]:
            if entry["kind"] not in ("schematic", "pcb"):
                raise ValueError("Image kind must be schematic or pcb")
            key = (entry["project_object_id"], entry["kind"], entry["document_id"])
            if key in self.entries:
                raise ValueError("Ambiguous image manifest entry")
            self.entries[key] = entry

    def image_for(self, state, document):
        item = self.entries.get((state.object_id, document.kind, document.id))
        if item is None:
            return {"status": "unavailable", "reason": "No exact state/document image in render manifest"}
        if item.get("status") in ("unavailable", "failed"):
            return dict(item, status="unavailable")
        target = (self.path.parent / item["path"]).resolve()
        if not target.is_relative_to(self.path.parent.resolve()):
            raise ValueError("Image path escapes render manifest directory")
        if not target.is_file():
            return dict(item, status="unavailable", reason="Render asset is missing")
        if hashlib.sha256(target.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("Rendered image checksum mismatch")
        from PIL import Image
        with Image.open(target) as image:
            if image.format != "PNG":
                raise ValueError("Rendered image must be a PNG")
            image.verify()
        return dict(item, status="available", path=str(target))


class PublishedImages:
    """Load a pinned encrypted image bundle using the dataset's local identity."""
    def __init__(self, archive, reference):
        self.archive, self.reference = archive, dict(reference)
        self._provider = None

    def image_for(self, state, document):
        if self._provider is None:
            from .archive import decrypt_volume
            from .source import sha256_file
            ref, archive = self.reference, self.archive
            if archive.identity is None:
                raise ValueError("Provide the local age identity to decrypt rendered images")
            if not re.fullmatch(r"[0-9a-f]{64}", ref["sha256"]):
                raise ValueError("Invalid rendered bundle checksum")
            cipher = archive.api.download_file(ref["repo_id"], "dataset", ref["path"],
                revision=ref["revision"], cache_dir=archive.cache / "hub",
                expected_sha256=ref["sha256"], file_size=ref["bytes"])
            destination = archive.cache / "rendered" / ref["sha256"]
            if not destination.exists():
                decrypt_volume(cipher, ref, archive.identity, destination, archive.age)
            manifest = destination / "images.json"
            if sha256_file(manifest) != ref["manifest_sha256"]:
                raise ValueError("Rendered image manifest checksum mismatch")
            self._provider = ImageManifest(manifest)
        return self._provider.image_for(state, document)
