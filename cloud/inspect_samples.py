"""Validate source bytes and inspect metadata structures on the cloud worker."""
import collections
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

from pcbdata.archive import decrypt_volume
from pcbdata.source import source_volumes
from pcbdata.source import sha256_file

SAMPLES = [
    "pcb-v3-retrospective-2a236aca-0001.tar.age",
    "v3-first-000001.tar.age",
    "pcb-v3-history-supplement-000001.tar.age",
    "public-products-000310.tar.age",
]


def describe(value, depth=0):
    if depth >= 3:
        return {"type": type(value).__name__, "length": len(value) if isinstance(value, (dict, list, str)) else None}
    if isinstance(value, dict):
        return {k: describe(v, depth + 1) for k, v in list(value.items())[:25]}
    if isinstance(value, list):
        return {"length": len(value), "examples": [describe(v, depth + 1) for v in value[:2]]}
    return value


def main():
    root = Path(os.environ["PCB_WORK_DIR"])
    indexes = Path(__file__).resolve().parents[1] / "sources"
    rows = {r["path"]: r for r in source_volumes(indexes)}
    mounts = json.loads(os.environ.get("PCB_SOURCE_MOUNTS", "{}"))
    report = {"code_commit": os.environ["PCB_CODE_COMMIT"], "volumes": []}
    with tempfile.TemporaryDirectory(prefix="pcb-identity-") as secret_dir:
        identity = Path(secret_dir) / "identity.txt"
        identity.write_text(os.environ["PCB_SOURCE_IDENTITY"])
        identity.chmod(0o600)
        for name in SAMPLES:
            row = rows[name]
            ref = f"{row['dataset']}:{row['version']}"
            if ref in mounts:
                source = Path(mounts[ref]) / name
            else:
                cache = root / "source-cache" / f"{row['dataset']}-v{row['version']}"
                cache.mkdir(parents=True, exist_ok=True)
                source = cache / name
                if not source.exists() or source.stat().st_size != row["bytes"] or sha256_file(source) != row["sha256"]:
                    print(json.dumps({"event": "download_start", "volume": name,
                                      "bytes": row["bytes"]}), flush=True)
                    command = [os.environ.get("PCB_BOHR", "bohr"), "--no-interactive", "wenyon", "dataset",
                               "download", row["dataset"], "--version", str(row["version"]), "--paths", name,
                               "--output-dir", str(cache), "--output", "json"]
                    download_env = {k: v for k, v in os.environ.items()
                                    if k not in ("MODELSCOPE_API_TOKEN", "PCB_SOURCE_IDENTITY")}
                    result = subprocess.run(command, capture_output=True, env=download_env)
                    if result.returncode:
                        raise RuntimeError(f"Wenyon download failed for {name}, exit {result.returncode}")
                    print(json.dumps({"event": "download_finished", "volume": name}), flush=True)
            target = root / "sample-files" / name.removesuffix(".tar.age")
            print(json.dumps({"event": "sample_start", "volume": name, "bytes": row["bytes"]}), flush=True)
            inventory_path = root / "sample-inventories" / (name + ".json")
            if inventory_path.exists():
                inventory = json.loads(inventory_path.read_text())
                if not target.exists():
                    raise ValueError("Sample inventory exists without extracted files")
            else:
                inventory = decrypt_volume(source, row, identity, target)
                inventory_path.parent.mkdir(exist_ok=True)
                inventory_path.write_text(json.dumps(inventory, ensure_ascii=False))
            metadata = []
            for entry in inventory:
                if entry["source_path"].endswith(".json") and entry["bytes"] < 10_000_000:
                    path = target / entry["source_path"]
                    try:
                        value = json.loads(path.read_bytes())
                        metadata.append({"path": entry["source_path"], "structure": describe(value)})
                    except (ValueError, UnicodeError) as error:
                        metadata.append({"path": entry["source_path"], "error": type(error).__name__})
                if len(metadata) >= 12:
                    break
            epro = []
            for entry in inventory:
                if entry["source_path"].endswith(".epro2"):
                    try:
                        with zipfile.ZipFile(target / entry["source_path"]) as archive:
                            epro.append({"path": entry["source_path"], "members": archive.namelist()[:30],
                                         "bad_member": archive.testzip()})
                    except (ValueError, zipfile.BadZipFile) as error:
                        epro.append({"path": entry["source_path"], "error": type(error).__name__})
                    if len(epro) >= 2:
                        break
            summary = {"source": row, "files": len(inventory),
                       "plaintext_bytes": sum(x["bytes"] for x in inventory),
                       "extensions": dict(collections.Counter(Path(x["source_path"]).suffix for x in inventory)),
                       "example_paths": [x["source_path"] for x in inventory[:20]],
                       "metadata": metadata, "epro2": epro}
            report["volumes"].append(summary)
            (root / "sample-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(json.dumps({"event": "sample_verified", "volume": name, "files": len(inventory)}), flush=True)
    print(json.dumps({"event": "inspection_complete", "report": str(root / "sample-report.json")}), flush=True)


if __name__ == "__main__":
    main()
