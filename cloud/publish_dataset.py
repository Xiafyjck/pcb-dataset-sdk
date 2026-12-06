import json
import hashlib
import os
from pathlib import Path
import tempfile

from pcbdata.publisher import Publisher


def main():
    root = Path(os.environ["PCB_WORK_DIR"])
    code = Path(__file__).resolve().parents[1]
    workspace_id = hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:12]
    staging = os.environ.get("PCB_STAGING_DIR", f"/tmp/pcb-publication-staging/{workspace_id}")
    with tempfile.TemporaryDirectory(prefix="pcb-publish-identity-") as secret_dir:
        identity = Path(secret_dir) / "identity.txt"
        identity.write_text(os.environ["PCB_SOURCE_IDENTITY"])
        identity.chmod(0o600)
        publisher = Publisher(root, code / "sources", code / "sources/release-recipient.txt", identity,
                              release=os.environ.get("PCB_RELEASE_ID", "20261206-v1"), staging_dir=staging)
        try:
            limit = os.environ.get("PCB_LIMIT_VOLUMES")
            publisher.run(limit=int(limit) if limit else None,
                          workers=int(os.environ.get("PCB_DOWNLOAD_WORKERS", "2")),
                          mounts=json.loads(os.environ.get("PCB_SOURCE_MOUNTS", "{}")))
        finally:
            publisher.catalog.close()


if __name__ == "__main__":
    main()
