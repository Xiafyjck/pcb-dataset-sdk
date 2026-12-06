"""Research access to pinned public catalogs and locally decrypted objects."""
import html
import json
from pathlib import Path
import re
import shutil
import tempfile

from .archive import decrypt_volume
from .relations import digest_id
from .source import sha256_file


class Dataset:
    def __init__(self, release="20261206-v1", cache_dir=None, identity=None, age="age", api=None,
                 allow_incomplete=False, expected_release_sha256=None, release_revision="master"):
        if api is None:
            from modelscope_hub import HubApi
            api = HubApi()
        self.api, self.age = api, age
        self.identity = Path(identity) if identity else None
        self.cache = Path(cache_dir or Path.home() / ".cache" / "pcb-datasets")
        self.cache.mkdir(parents=True, exist_ok=True)
        control = "Mask2X/pcb-raw-materials"
        release_path = "latest.json" if release == "latest" else f"releases/{release}.json"
        path = self.api.download_file(control, "dataset", release_path, revision=release_revision,
                                      cache_dir=self.cache / "hub", expected_sha256=expected_release_sha256)
        self.release = json.loads(Path(path).read_text())
        if self.release["state"] != "complete" and not allow_incomplete:
            raise ValueError("This release is still building; use allow_incomplete=True only for explicit preview")
        self.reference = self.release["catalog"]
        receipt = self.reference["receipt"]
        receipt_path = self.api.download_file(receipt["repo_id"], "dataset", receipt["path"],
                                              revision=receipt["revision"], cache_dir=self.cache / "hub",
                                              expected_sha256=receipt["sha256"], file_size=receipt["bytes"])
        self.hashes = json.loads(Path(receipt_path).read_text())["files"]
        self._objects = {}

    def _catalog(self, relative):
        expected = self.hashes[relative]
        return Path(self.api.download_file(self.reference["repo_id"], "dataset",
                                           self.reference["path_prefix"] + "/" + relative,
                                           revision=self.reference["revision"], cache_dir=self.cache / "hub",
                                           expected_sha256=expected["sha256"], file_size=expected["bytes"]))

    def entities(self, kind="project"):
        return [row for row in json.loads(self._catalog("entities.json").read_text()) if row["kind"] == kind]

    def project(self, project_id, kind="project"):
        key = digest_id(kind, project_id)
        return json.loads(self._catalog(f"entities/{key[:2]}/{key}.json").read_text())

    def history(self, project_id):
        groups = {}
        for fact in self.project(project_id)["facts"]:
            if fact["kind"] != "revision" or not fact["data"].get("version"):
                continue
            version = fact["data"]["version"]
            groups.setdefault(version, {"version": version, "observations": []})["observations"].append(fact)
        result = []
        for group in groups.values():
            observations = group["observations"]
            parents = {x["data"].get("parent") for x in observations if x["data"].get("parent_recorded")}
            objects = {x["data"].get("design_sha256") for x in observations if x["data"].get("design_sha256")}
            group["parent_conflict"] = len(parents) > 1
            group["object_conflict"] = len(objects) > 1
            group["parent_recorded"] = bool(parents)
            group["parent"] = next(iter(parents)) if len(parents) == 1 else None
            group["object_ids"] = sorted(objects)
            result.append(group)
        return sorted(result, key=lambda x: (min((o["data"].get("index", 10**12) for o in x["observations"]), default=10**12), x["version"]))

    def object_location(self, object_id):
        if not isinstance(object_id, str) or not re.fullmatch(r"[0-9a-f]{64}", object_id):
            raise ValueError("Expected a lowercase SHA-256 object ID")
        if object_id not in self._objects:
            prefix = object_id[:2]
            relative = f"objects/{prefix}.jsonl"
            if relative not in self.hashes:
                raise FileNotFoundError(f"Object is not available in this release: {object_id}")
            with self._catalog(relative).open() as stream:
                for line in stream:
                    row = json.loads(line)
                    self._objects[row["object_id"]] = row
        if object_id not in self._objects:
            raise FileNotFoundError(f"Object is not available in this release: {object_id}")
        return self._objects[object_id]

    def fetch_object(self, object_id, output=None):
        location = self.object_location(object_id)
        if location["member_path"] != "objects/" + object_id:
            raise ValueError("Invalid content-addressed archive member")
        if self.identity is None:
            raise ValueError("Provide the local age identity file to decrypt content")
        cipher = self.api.download_file(location["repo_id"], "dataset", location["path"],
                                        revision=location["revision"], cache_dir=self.cache / "hub",
                                        expected_sha256=location["cipher_sha256"], file_size=location["cipher_bytes"])
        plain = self.cache / "decrypted" / location["cipher_sha256"]
        if not plain.exists():
            row = {"path": location["path"], "bytes": location["cipher_bytes"], "sha256": location["cipher_sha256"]}
            decrypt_volume(cipher, row, self.identity, plain, self.age)
        path = plain / location["member_path"]
        if path.stat().st_size != location["object_bytes"] or sha256_file(path) != object_id:
            raise ValueError("Decrypted object failed its original byte checksum")
        if output is not None:
            output = Path(output)
            output.parent.mkdir(parents=True, exist_ok=True)
            if output.exists():
                if output.is_file() and sha256_file(output) == object_id:
                    return output
                raise FileExistsError(f"Refusing to overwrite different existing content: {output}")
            with path.open("rb") as source, output.open("xb") as target:
                shutil.copyfileobj(source, target, 4 * 1024 * 1024)
            return output
        return path

    def fetch_revision(self, project_id, revision_id, output):
        candidates = [x for x in self.history(project_id) if x["version"] == revision_id]
        if not candidates:
            raise KeyError(revision_id)
        objects = candidates[0]["object_ids"]
        if len(objects) != 1:
            raise ValueError("Revision has missing or conflicting design objects; inspect observations and select an object")
        return self.fetch_object(objects[0], output)

    def view(self, project_id, output_dir):
        project = self.project(project_id)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        gifs = sorted({f["data"]["gif_sha256"] for f in project["facts"]
                       if f["kind"] == "frame" and f["data"].get("gif_sha256")})
        images, missing = [], []
        for digest in gifs:
            name = digest + ".gif"
            try:
                self.fetch_object(digest, output_dir / name)
                images.append(f'<img src="{name}" alt="Original history preview">')
            except FileNotFoundError:
                missing.append(digest)
        rows = []
        for revision in self.history(project_id):
            first = revision["observations"][0]["data"]
            parent = revision["parent"] if revision["parent_recorded"] else "not recorded"
            rows.append("<tr>" + "".join(f"<td>{html.escape(str(x))}</td>" for x in
                        [first.get("index", ""), revision["version"], parent, first.get("saved_at", ""),
                         len(revision["observations"])]) + "</tr>")
        title = html.escape(" / ".join(project["names"]) or project_id)
        page = ('<!doctype html><meta charset="utf-8">'
                '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src \'self\' data:; style-src \'unsafe-inline\'">'
                f'<title>{title}</title><style>body{{font:16px system-ui;margin:32px}}img{{max-width:100%}}'
                'td,th{padding:8px;border:1px solid #ddd}table{border-collapse:collapse}</style>'
                f'<h1>{title}</h1><p>{html.escape(project_id)}</p>' + "".join(images) +
                f'<p>Unavailable previews in this release: {len(missing)}</p>'
                '<table><thead><tr><th>Ordinal</th><th>Revision</th><th>Parent</th><th>Saved at</th><th>Source observations</th></tr></thead><tbody>'
                + "".join(rows) + "</tbody></table>")
        destination = output_dir / "index.html"
        destination.write_text(page)
        return destination
