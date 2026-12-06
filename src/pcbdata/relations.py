"""Conservative relationship extraction; original metadata remains an object.

Never infer a project UUID from the eight-character delivery case label, or a
parent revision from a list index. Every normalized fact points to source JSON.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import re

UUID = re.compile(r"^[0-9a-f]{32}$", re.I)
HEX = re.compile(r"^[0-9a-f]{64}$", re.I)
REVISION_FIELDS = ("version", "parent", "index", "label", "saved_at", "saved_at_source",
                   "save_timestamps_ms", "chunks", "documents", "pcb_documents", "pcb_geometry",
                   "design", "design_sha256", "status", "design_bytes")
PROJECT_FIELDS = ("uuid", "name", "url", "license", "path", "origin", "state")
HISTORY_FIELDS = ("branch_uuid", "history_head", "history_root", "expected_revisions",
                  "expected_chunks", "coverage", "initial_is_blank", "status", "exported_files",
                  "unconverted_ordinals", "verified_prefix_ordinals", "canonical_eligible",
                  "official_history_revisions", "start_ordinal", "end_ordinal", "verified_ordinal_spans",
                  "unverified_ordinal_spans", "prior_verified_ordinal_spans", "normalized_numeric_group_operations")
RESOURCE_FIELDS = ("url", "roles", "name", "state", "reason", "path", "size", "sha256", "md5")


def digest_id(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def volume_id(row):
    return digest_id(row["dataset"], row["version"], row["path"], row["sha256"])


def normalized_reference(metadata_path, relative):
    if not isinstance(relative, str) or not relative or relative.startswith(("/", "http:", "https:")):
        return None
    # Public resource manifests use root-relative "assets/..."; history
    # metadata uses directory-relative "design/...". HTML may use ../ links.
    path = posixpath.normpath(relative if relative.startswith("assets/") else
                             posixpath.join(posixpath.dirname(metadata_path), relative))
    if path == ".." or path.startswith("../") or "\\" in path or "\x00" in path:
        return None
    return path


def path_identity(path):
    parts = PurePosixPath(path).parts
    if len(parts) >= 4 and parts[0] == "content" and parts[1] in ("project", "article"):
        return parts[1], parts[2], None
    if len(parts) >= 3 and parts[0] == "public-default-history" and UUID.fullmatch(parts[1]):
        return "project", parts[1], None
    if len(parts) >= 3 and parts[0] in ("complete", "partial", "partial-previews", "increment"):
        return "project", None, parts[1]
    return None, None, None


def theme_for(row, path):
    if row["lane"] == "v3":
        return "pcb-design-history"
    if path.startswith("content/article/") or PurePosixPath(path).name == "comments.json":
        return "pcb-raw-materials"
    if path.startswith(("content/project/", "assets/")):
        return "pcb-projects"
    return "pcb-raw-materials"


def extract_relations(root, inventory, row):
    root = Path(root)
    source_id = volume_id(row)
    facts, issues = [], []
    contexts = {}
    documents = {}
    by_path = {entry["source_path"]: entry for entry in inventory}

    def fact(kind, entry, pointer, entity_kind, entity_id, case_alias, payload):
        record = {"record_id": digest_id(source_id, entry["source_path"], pointer, kind),
                  "kind": kind, "entity_kind": entity_kind, "entity_id": entity_id,
                  "case_alias": case_alias, "source_id": source_id,
                  "metadata_path": entry["source_path"], "metadata_object": entry["sha256"],
                  "json_pointer": pointer, "data": payload}
        facts.append(record)
        return record

    def sequence(doc, name, path):
        value = doc.get(name, [])
        if not isinstance(value, list):
            issues.append({"kind": "invalid_metadata_field", "source_path": path, "field": name,
                           "actual_type": type(value).__name__})
            return []
        return value

    for entry in inventory:
        path = entry["source_path"]
        if not path.endswith(".json"):
            continue
        if entry["bytes"] > 64 * 1024 * 1024:
            issues.append({"kind": "metadata_size_limit", "source_path": path, "object_id": entry["sha256"]})
            continue
        try:
            documents[path] = json.loads((root / path).read_bytes())
        except (ValueError, UnicodeError):
            issues.append({"kind": "invalid_json", "source_path": path, "object_id": entry["sha256"]})
            continue
        doc = documents[path]
        kind, entity_id, alias = path_identity(path)
        if PurePosixPath(path).name in ("revisions.json", "range.json") and isinstance(doc, dict):
            project = doc.get("project")
            if isinstance(project, dict) and isinstance(project.get("uuid"), str):
                entity_id = project["uuid"]
                contexts[str(PurePosixPath(path).parent)] = entity_id
                payload = {k: project[k] for k in PROJECT_FIELDS if k in project}
                payload.update({k: doc[k] for k in HISTORY_FIELDS if k in doc})
                fact("project", entry, "/project", "project", entity_id, alias, payload)
                if alias:
                    fact("case_alias", entry, "/project/uuid", "project", entity_id, alias, {"alias": alias})
            for index, revision in enumerate(sequence(doc, "revisions", path)):
                if not isinstance(revision, dict):
                    issues.append({"kind": "invalid_revision_record", "source_path": path, "index": index})
                    continue
                payload = {k: revision[k] for k in REVISION_FIELDS if k in revision}
                payload["parent_recorded"] = "parent" in revision
                payload["branch_uuid"] = doc.get("branch_uuid")
                payload["source_context"] = {k: doc[k] for k in HISTORY_FIELDS if k in doc}
                payload["design_source_path"] = normalized_reference(path, revision.get("design"))
                fact("revision", entry, f"/revisions/{index}", "project", entity_id, alias, payload)
        elif PurePosixPath(path).name in ("manifest.json", "detail.json") and kind:
            if isinstance(doc, dict):
                payload = {k: doc[k] for k in PROJECT_FIELDS if k in doc}
                payload["gaps"] = doc.get("gaps", [])
                fact(kind, entry, "", kind, entity_id, alias, payload)
                if isinstance(doc.get("uuid"), str) and doc["uuid"] != entity_id:
                    issues.append({"kind": "identity_conflict", "source_path": path,
                                   "path_id": entity_id, "metadata_id": doc["uuid"]})
                for index, resource in enumerate(sequence(doc, "resources", path)):
                    if isinstance(resource, dict):
                        payload = {k: resource[k] for k in RESOURCE_FIELDS if k in resource}
                        payload["source_path"] = normalized_reference(path, resource.get("path"))
                        fact("resource", entry, f"/resources/{index}", kind, entity_id, alias, payload)

    for entry in inventory:
        path = entry["source_path"]
        doc = documents.get(path)
        if not isinstance(doc, dict):
            continue
        if path.endswith(".frames.json"):
            kind, entity_id, alias = path_identity(path)
            entity_id = contexts.get(str(PurePosixPath(path).parent), entity_id)
            for index, frame in enumerate(sequence(doc, "frames", path)):
                if not isinstance(frame, dict):
                    continue
                fields = ("version", "index", "saved_at", "design", "design_sha256", "document")
                payload = {k: frame[k] for k in fields if k in frame}
                payload.update({"gif": doc.get("gif"), "gif_sha256": doc.get("gif_sha256"),
                                "gif_source_path": normalized_reference(path, doc.get("gif")),
                                "design_source_path": normalized_reference(path, frame.get("design"))})
                fact("frame", entry, f"/frames/{index}", "project", entity_id, alias, payload)
        # Preserve and audit per-volume packing-list claims. The packing list
        # itself is not expected to contain its own recursively defined hash.
        if "/" not in path and "files" in doc and "files" in PurePosixPath(path).name:
            claims = doc["files"]
            if isinstance(claims, dict):
                claims = [dict(value, path=key) for key, value in claims.items() if isinstance(value, dict)]
            if isinstance(claims, list):
                for claim in claims:
                    if not isinstance(claim, dict) or "path" not in claim:
                        continue
                    actual = by_path.get(claim["path"])
                    expected_size = claim.get("bytes", claim.get("size"))
                    if actual is None or (claim.get("sha256") and claim["sha256"] != actual["sha256"]) or (
                            expected_size is not None and expected_size != actual["bytes"]):
                        issues.append({"kind": "source_manifest_disagreement", "manifest_path": path,
                                       "claim": claim, "actual": actual})
    return facts, issues
