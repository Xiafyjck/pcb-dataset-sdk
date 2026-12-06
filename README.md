# PCB Dataset SDK

Lossless publication and research access for PCB design histories, projects,
and raw supporting materials. Development is in progress; a complete dataset
release has not yet been published.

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

Source data rights and attribution are preserved; the code repository does not
assign a new license to third-party source files.
