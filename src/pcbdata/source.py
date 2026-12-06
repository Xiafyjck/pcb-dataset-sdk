"""Read the pinned original delivery indexes without rewriting source evidence."""

import hashlib
import json
from pathlib import Path

INDEX_DIGESTS = {
    "pcb-delivery-parts.json": "0e2984cb18310643f858eb8b28c209f603cf3798780560ebbba144590aa89b49",
    "pcb-v3-supplement-index.json": "aa629a55aa0f56958c18dc9f8ac205b788c0e01160d5b09198ff30c1e655ebf0",
}


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_volumes(directory):
    documents = {}
    for name, expected in INDEX_DIGESTS.items():
        raw = (Path(directory) / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"Source index checksum mismatch: {name}")
        documents[name] = json.loads(raw)
    rows = []
    for group in documents["pcb-delivery-parts.json"]["datasets"]:
        for item in group["files"]:
            rows.append(dict(item, dataset=group["dataset"], version=group["version"],
                             lane=group["lane"], source_index="pcb-delivery-parts.json"))
    for item in documents["pcb-v3-supplement-index.json"]["files"]:
        rows.append(dict(item, lane="v3", source_index="pcb-v3-supplement-index.json"))
    identities = [(r["dataset"], r["version"], r["path"]) for r in rows]
    if len(set(identities)) != len(identities):
        raise ValueError("Repeated source volume identity")
    return rows
