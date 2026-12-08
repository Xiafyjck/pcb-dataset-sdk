> 本文说明底层归档与发布。研究者请先使用[训练样本入口](../README.md)。

# PCB Dataset SDK

**中文入口：[交付内容、数据组织与使用说明](README.zh-CN.md)。**

当前已实现 Python SDK、命令行、加密发布流水线，以及“原始 GIF + 版本表”的本地 HTML 预览。
全量发布仍在进行；目前 SDK 固定预览目录只有一个工程、四个设计版本。
已上传分卷的数量与 SDK 预览目录的规模是两回事，完整状态以 release manifest 为准。

Lossless publication and research access for PCB design histories, projects,
and raw supporting materials. Release completeness is reported by the published
release manifest; a manifest marked `building` is not a complete dataset release.

The release separates immutable file bytes from file occurrences and project
revision relationships. Encrypted content packages live on ModelScope; public
manifests describe provenance, quality issues and storage locations. Attachments
remain ordinary files. Original metadata is retained alongside normalized views.

Publication destinations (the full release is still being built):

- [Mask2X/pcb-design-history](https://modelscope.cn/datasets/Mask2X/pcb-design-history)
- [Mask2X/pcb-projects](https://modelscope.cn/datasets/Mask2X/pcb-projects)
- [Mask2X/pcb-raw-materials](https://modelscope.cn/datasets/Mask2X/pcb-raw-materials)

```text
Project
  |
  +--> Revision -- parent (when recorded) --> Parent revision
  |      |
  |      v
  +--> File occurrence <---- Source volume + original path
             |
             v
       Content object (SHA-256)
             |
             v
       Public manifest locator
       (repository + commit + shard path + member path)
             |
             v
       age-encrypted shard on ModelScope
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

Use Python 3.11 or later, install the hub extra, and install the official
`age` executable (version 1.4.0 was validated with this publication's key):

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

The publishing process prepares up to two future source volumes concurrently
while publishing the current volume. It authenticates each whole source, preserves original bytes and tar metadata,
deduplicates object storage, and encrypts independently retriable packages.
Up to four content packages are encrypted concurrently, blob transfers are
batched, and package readbacks run concurrently. `PCB_PACKAGE_WORKERS` controls
this bounded parallelism (1–8); original downloads remain separately bounded.
Preparation workers download, authenticate, extract and parse their own volume;
only the publication thread writes the shared catalog and assigns deduplicated
object locations. `PCB_DOWNLOAD_WORKERS` controls preparation concurrency
(1–8, default 2), with at most that many future volumes plus the current one staged.
Exact counters update in the same SQLite transaction as immutable-row inserts
and source completion. Existing catalogs receive one initial recount; subsequent
volumes read nine counters instead of rescanning every growing index on the
shared filesystem. Release export independently recounts the original tables
and fails if the totals disagree. Journal durability and byte verification are
unchanged. Timestamped `stage_start` / `stage_end` events expose source fetching,
catalog writes, encryption, upload, cleanup and statistics time separately.
Every uploaded package and source manifest is downloaded back and checked before
that source is marked complete. Each object locator pins a ModelScope commit.
Newly committed files receive bounded readback retries. For content packages,
if a snapshot remains unreadable after a two-minute retry window, the publisher
can create a new snapshot and verify the unchanged ciphertext there (at most
four snapshots). Every locator pins the exact commit that passed full byte/hash
verification. Metadata uploads have a ten-minute retry window. Hash mismatches
do not trigger snapshot replacement. Persistent failures retain the source and
stop publication; an upload success response alone never marks it complete.
Source-volume completion markers and public manifests remain remotely available;
the local SQLite catalog and progress file live on the cloud shared filesystem.

### Verified preview

The one-project preview in `releases/20261206-v1.preview.json` pins a release
document and its SHA-256 independently of ModelScope's moving branch. Its four
design files passed a download, decryption and original-byte hash comparison;
the acceptance record is in `validation/small-sample-roundtrip.json`.

```python
import json
from pathlib import Path
from pcbdata import Dataset

lock = json.loads(Path("releases/20261206-v1.preview.json").read_text())
preview = Dataset(
    lock["release_id"],
    release_revision=lock["revision"],
    expected_release_sha256=lock["sha256"],
    allow_incomplete=True,
    identity="/private/path/key.txt",
)
print(preview.entities())
```

The preview is a deliberately incomplete release. Use its recorded commit with
`--release-revision` and add `--allow-incomplete` when opening it. The full
publication does not become complete until all 702 source volumes pass their
verification and the final release manifest is published.

Full publication has 702 expected source volumes. A preview or partially built
catalog must not be interpreted as a complete release. Per-volume manifests
include source discrepancies instead of silently discarding the affected files.

## Cloud processing

The active route uses an existing authorized Bohrium development task and
downloads individual pinned Wenyon volumes directly. Original encrypted volumes,
publication packages and resumable state use `/trisol/output/pcb-publication` on
its shared filesystem; the Mac is only a code and control workstation. Temporary
extracted files use a private directory under the cloud node's `/tmp` by default
(`PCB_STAGING_DIR` overrides it). Original encrypted source volumes, inventories
and checkpoints remain on the shared filesystem until publication is verified.
If node-local staging disappears, it is rebuilt from the retained source;
unfinished legacy staging directories are reused on restart. The mounted
dataset route is also supported by `cloud/bootstrap.py`, but is not required
for this publication.

Four representative complete-history, baseline-history, partial-history and
public-project volumes have been validated, covering 2,367 original files.
Checks include ciphertext size and SHA-256, authentication of each entire age
stream, and an inventory of original member bytes and tar metadata. Derived
reports do not replace the original documents.

The project-authorized GPU keepalive process is supervised by the processing
job, terminates with it, and does not generate synthetic CPU load.

`cloud/direct_launcher.py` runs code from a fixed Git commit and uses an isolated
publication workspace. The launcher reads a personal Config Vault
group in-process; credential values never appear in remote exec arguments.
Additional Python dependencies go into the publication workspace, leaving
existing development environments unchanged. Never add credentials or raw
data to this repository.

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

Transient source-download and Hub availability errors retry from durable
checkpoints, with six source-operation attempts by default and increasing
delays. `cloud/status.py` exposes `retry_state` while recovering or after
exhaustion. Authentication, format and checksum failures still stop the run.
HTTP 429 is handled separately: the publisher persists the server's retry
deadline in `hub-rate-limit.json`, reports a waiting heartbeat, and resumes no
earlier than that deadline. This wait survives a process restart and does not
consume the six short transient-error attempts. The pinned Hub SDK's commit
boundary is guarded so its internal retries cannot ignore a policy-related 429.
Successful metadata commits are saved locally before readback; a readback retry
reuses that immutable commit and still verifies the full file hash instead of
creating another identical commit. Quota waits do not bypass repository limits.
Four packages can upload and read back concurrently; each readback uses a
single stream to avoid multiplying requests against newly created snapshots.
A source becomes complete only after full ciphertext readback and checksum
verification, followed by verified manifest and completion-marker uploads.

Source data rights and attribution are preserved; the code repository does not
assign a new license to third-party source files.
