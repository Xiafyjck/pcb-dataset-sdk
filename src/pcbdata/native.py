"""Read EasyEDA V3 state without modifying its original project archive.

Record resolution follows the published ticket/client rule. Training views
omit deleted documents, while original records remain in the archive and in
the extracted per-document logs.
"""
from dataclasses import dataclass, field
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import zipfile

from .archive import safe_relative


class NativeFormatError(ValueError):
    pass


def _stable(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass
class NativeDocument:
    id: str
    doc_type: str
    header: dict
    records: dict = field(default_factory=dict)
    source_blocks: list = field(default_factory=list)
    raw: bytearray = field(default_factory=bytearray, repr=False)

    def payload(self, record_type):
        values = [row["data"] for row in self.records.values()
                  if row["header"]["type"] == record_type and isinstance(row["data"], dict)]
        if len(values) > 1:
            raise NativeFormatError(f"Ambiguous {record_type} record in {self.id}")
        return values[0] if values else {}

    @property
    def meta(self):
        return self.payload("META")

    @property
    def deleted(self):
        return self.payload("DELETE_DOC").get("isDelete") in (True, 1)

    @property
    def title(self):
        return self.meta.get("title") or self.id

    @property
    def data(self):
        return {"schema": "easyeda-v3-records/1", "document_id": self.id,
                "document_type": self.doc_type, "metadata": copy.deepcopy(self.meta),
                "deleted": self.deleted,
                "records": [copy.deepcopy(row) for _, row in sorted(self.records.items()) if row["data"] not in (None, "")]}


class NativeProject:
    """Resolved design-document inventory plus byte-exact source fragments."""
    TYPES = {"BOARD", "SCH", "SCH_PAGE", "PCB"}

    def __init__(self, archive, cache_dir, *, include_libraries=False, max_log_bytes=2 * 1024**3):
        self.file = Path(archive)
        self.cache_dir = Path(cache_dir)
        self.documents = {}
        self.document_type_counts = {}
        self.project_metadata = {}
        total = 0
        with zipfile.ZipFile(self.file) as packed:
            names = packed.namelist()
            if len(names) != len(set(names)):
                raise NativeFormatError("Duplicate ZIP member name")
            logs = [item for item in packed.infolist() if item.filename.endswith(".epru")]
            if not logs:
                raise NativeFormatError("No EasyEDA V3 .epru log in the project archive")
            if "project2.json" in names:
                self.project_metadata = json.loads(packed.read("project2.json"))
            for member in logs:
                safe_relative(member.filename)
                total += member.file_size
                if total > max_log_bytes:
                    raise NativeFormatError("Project log exceeds max_log_bytes; original archive is retained")
                current = None
                block_client = ""
                offset = 0
                with packed.open(member) as stream:
                    for line_number, raw in enumerate(stream, 1):
                        start = offset
                        offset += len(raw)
                        stripped = raw.strip()
                        if not stripped:
                            if current is not None:
                                current.raw.extend(raw)
                            continue
                        try:
                            header, end = json.JSONDecoder().raw_decode(stripped.decode("utf-8-sig"))
                            remainder = stripped.decode("utf-8-sig")[end:]
                            if not remainder.startswith("||"):
                                raise ValueError("Missing record separator")
                            body = remainder[2:]
                            if body.endswith("|"):
                                body = body[:-1]
                            data = json.loads(body) if body else ""
                        except (ValueError, UnicodeError) as error:
                            raise NativeFormatError(f"Invalid record at {member.filename}:{line_number}") from error
                        record_type = header.get("type") if isinstance(header, dict) else None
                        if record_type in ("DOCHEAD", "DOCTYPE"):
                            if not isinstance(data, dict) or not isinstance(data.get("uuid"), str) or not data["uuid"]:
                                raise NativeFormatError("Document header has no string UUID")
                            kind = data.get("docType")
                            block_client = data.get("client", "")
                            if not isinstance(block_client, str):
                                raise NativeFormatError("Document client must be a string")
                            key = (kind, data["uuid"])
                            self.document_type_counts.setdefault(kind, set()).add(data["uuid"])
                            if kind not in self.TYPES and not include_libraries:
                                current = None
                                continue
                            current = self.documents.setdefault(key, NativeDocument(data["uuid"], kind, data))
                            current.source_blocks.append({"member": member.filename, "offset": start,
                                                          "line": line_number})
                            current.raw.extend(raw)
                            continue
                        if current is None:
                            continue
                        current.raw.extend(raw)
                        if not isinstance(record_type, str) or "id" not in header:
                            raise NativeFormatError(f"Unsupported record identity at {member.filename}:{line_number}")
                        ticket = header.get("ticket")
                        if not isinstance(ticket, int) or isinstance(ticket, bool):
                            raise NativeFormatError("Record ticket must be an integer")
                        key = _stable([record_type, header["id"]])
                        previous = current.records.get(key)
                        row = {"header": header, "data": data, "client": block_client}
                        if previous is None:
                            current.records[key] = row
                            continue
                        old_ticket = previous["header"]["ticket"]
                        old_client = previous["client"]
                        if ticket == old_ticket and block_client == old_client and _stable(data) != _stable(previous["data"]):
                            raise NativeFormatError(f"Conflicting values at the same source clock: {current.id}/{key}")
                        if ticket > old_ticket or (ticket == old_ticket and block_client < old_client):
                            current.records[key] = row
        self.document_type_counts = {kind: len(ids) for kind, ids in self.document_type_counts.items()}

    def active(self, doc):
        if doc.deleted:
            return False
        if doc.doc_type == "SCH_PAGE":
            parent = self.documents.get(("SCH", doc.meta.get("schematic")))
            if parent is None or not self.active(parent):
                return False
        board_id = self.board_id(doc)
        board = self.documents.get(("BOARD", board_id))
        return board is None or not board.deleted

    def board_id(self, doc):
        if doc.doc_type == "SCH_PAGE":
            parent = self.documents.get(("SCH", doc.meta.get("schematic")))
            return parent.meta.get("board") if parent else None
        return doc.meta.get("board")

    def selected(self, kind):
        source_type = {"schematic": "SCH_PAGE", "pcb": "PCB"}[kind]
        return sorted((doc for doc in self.documents.values() if doc.doc_type == source_type and self.active(doc)),
                      key=lambda doc: (str(self.board_id(doc) or ""), doc.title, doc.id))

    def document_file(self, doc):
        """A document log fragment needs the original project for its libraries."""
        digest = hashlib.sha256(doc.raw).hexdigest()
        destination = self.cache_dir / "documents" / (digest + ".epru")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
                temporary = Path(output.name)
                output.write(doc.raw)
            temporary.replace(destination)
        elif hashlib.sha256(destination.read_bytes()).hexdigest() != digest:
            raise ValueError("Cached document log failed its byte hash")
        return destination

    def document_json(self, doc):
        raw = (_stable(doc.data) + "\n").encode()
        digest = hashlib.sha256(raw).hexdigest()
        destination = self.cache_dir / "records" / (digest + ".json")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and destination.read_bytes() != raw:
            raise ValueError("Cached document records changed")
        if not destination.exists():
            destination.write_bytes(raw)
        return destination
