# PCB Dataset SDK

Lossless publication and research access for PCB design histories, projects,
and raw supporting materials. Release completeness is reported by the published
release manifest; a manifest marked `building` is not a complete dataset release.

The release separates immutable file bytes from file occurrences and project
revision relationships. Encrypted content packages live on ModelScope; public
manifests describe provenance, quality issues and storage locations. Attachments
remain ordinary files. Original metadata is retained alongside normalized views.

Planned datasets:

- `Mask2X/pcb-design-history`
- `Mask2X/pcb-projects`
- `Mask2X/pcb-raw-materials`

```mermaid
flowchart LR
    P[Project] --> R[Revision]
    R -->|parent| R0[Earlier revision]
    P --> F[File occurrence]
    R --> F
    F --> O[Content object SHA-256]
    O --> S[Encrypted shard]
    S --> D[ModelScope dataset revision]
```

Two revisions may refer to the same file object without merging their history
records. Project attachments without version evidence are not assigned to every
revision. Wenyon dataset versions and ModelScope release commits are distinct
from source design revision identifiers.

## Source audit

The pinned original indexes enumerate 702 encrypted volumes from 84 dataset
versions, totaling 1,357,180,467,070 bytes. Index totals are not counts of unique
design revisions. A case-summary discrepancy and ambiguous coverage fields must
be reconciled against per-volume inventories and original revision metadata.

```sh
python -m pip install -e .
pcbdata sources --indexes sources
```

## Research client

Install the hub extra and the official `age` executable:

```sh
python -m pip install -e '.[hub]'
pcbdata list --release 20261206-v1
pcbdata history PROJECT_UUID --release 20261206-v1
pcbdata fetch PROJECT_UUID REVISION_ID --identity /private/path/key.txt --out design.epro2
pcbdata view PROJECT_UUID --identity /private/path/key.txt --out ./preview
```

```python
from pcbdata import Dataset

dataset = Dataset("20261206-v1", identity="/private/path/key.txt")
projects = dataset.entities()
history = dataset.history(projects[0]["id"])
```

The client rejects releases still marked `building` unless explicitly opened
with `allow_incomplete=True` (CLI: `--allow-incomplete`). History returns each
revision's source observations and flags conflicting parents or design hashes.
Missing parent fields remain unknown. Original metadata bytes remain accessible
through their object IDs. The auxiliary HTML viewer uses original GIF previews
and an escaped revision table; it does not execute source HTML or load remote
scripts. It is not a CAD editor or a per-action replay.

For a reproducible run, set `release_revision` (CLI: `--release-revision`) to
the ModelScope commit containing the desired release document. The document in
turn pins all lookup catalogs and encrypted objects. An independently obtained
`expected_release_sha256` can also authenticate that document.

The publishing process downloads at most two source volumes concurrently,
authenticates each whole source, preserves original bytes and tar metadata,
deduplicates object storage, and encrypts independently retriable packages.
Up to four content packages are encrypted concurrently, blob transfers are
batched, and package readbacks run concurrently. `PCB_PACKAGE_WORKERS` controls
this bounded parallelism (1–8); original downloads remain separately bounded.
Every uploaded package and source manifest is downloaded back and checked before
that source is marked complete. Each object locator pins a ModelScope commit.
Newly committed files that temporarily return 404 are retried for up to ten
minutes; completion still requires a full byte/hash match, never just an upload
success response. Persistent failures retain the source and stop publication.
Source-volume completion markers and public manifests remain remotely available;
the local SQLite catalog and progress file live on the cloud shared filesystem.

Full publication has 702 expected source volumes. A preview or partially built
catalog must not be interpreted as a complete release. Per-volume manifests
include source discrepancies instead of silently discarding the affected files.

## Cloud processing

`cloud/bootstrap.py` runs from an immutable Git commit in a Trisol custom task.
Wenyon source versions are mounted read-only. Working data and resumable state
use `/trisol/output/pcb-publish`, not the container temporary disk. Credentials
are injected from a personal Config Vault group. Never add credentials or raw
data to this repository.

The first cloud job validates representative complete history, baseline history,
partial history and public-project volumes. It verifies ciphertext size and
SHA-256, authenticates the entire age stream, records every member's bytes and
tar metadata, and reports JSON/epro2 structure. Derived reports do not replace
the original documents.

The project-authorized GPU keepalive process is supervised by the processing
job, terminates with it, and does not generate synthetic CPU load.

An existing authorized Bohrium development task can instead run
`cloud/direct_launcher.py`. This route downloads individual pinned Wenyon
volumes using the installed `bohr` CLI, verifies their delivery checksums and
uses an isolated publication workspace. The launcher reads a personal Vault
group in-process; credential values never appear in remote exec arguments.
Additional Python dependencies go into the publication workspace, leaving
existing development environments unchanged.

Dispatch and inspect a detached run from an authenticated controller:

```sh
python cloud/dispatch.py --job JOB_ID --vault-group VAULT_GROUP_ID --mode publish
python cloud/status.py --job JOB_ID
```

Use `--bohr /path/to/bohr` if it is not on PATH. `VOUCH_CONFIG_DIR` can select an
isolated authenticated controller profile. A successful launcher start is not
completion: inspect `source_states`, `last_exported_release.state` and the
702-volume target. Re-dispatching while the workspace is locked reports the
existing run; after a failure, verified completed sources are skipped.

Source data rights and attribution are preserved; the code repository does not
assign a new license to third-party source files.
