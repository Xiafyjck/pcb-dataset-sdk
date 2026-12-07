#!/usr/bin/env python3
"""Execute the SDK/CLI demo and capture real commands, output and timings.

Requires PCB_DATASET_KEY, PCB_DATASET_CACHE and AGE_BIN environment variables.
The key value is never read by this script or included in the capture. The SDK
passes the key file to age. Full exports stay in --work, outside the repository.
Only the selected, authorized preview PNGs and path-sanitized execution log are
copied to --out. No network or command outputs are fabricated.
"""
from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
import traceback


STEPS = [
    ("load", "加载固定预览", '''import os, json
from pathlib import Path
from pcbdata import load_dataset

data = load_dataset(
    "preview", identity=os.environ["PCB_DATASET_KEY"],
    cache_dir=os.environ["PCB_DATASET_CACHE"],
    age=os.environ["AGE_BIN"],
)
pairs = list(data)
print("verified training pairs:", len(pairs))'''),
    ("relations", "检查明确父子关系", '''sample = pairs[0]
record = sample.record(images="required")
print("parent_is_explicit:", record["provenance"]["parent_is_explicit"])
for side in ("before", "after"):
    state = getattr(sample, side)
    print(side, state.revision_id)
    print("  schematics:", len(state.schematics), "pcbs:", len(state.pcbs))'''),
    ("attributes", "读取真实文档属性", '''sch = sample.after.schematics[0]
pcb = sample.after.pcbs[0]
for doc in (sch, pcb):
    print(doc.kind, doc.title, doc.id)
    print("  file:", doc.file.suffix, doc.file.stat().st_size, "bytes")
    print("  data:", doc.data["schema"], len(doc.data["records"]), "records")
    print("  image:", doc.image.mode, doc.image.size)'''),
    ("save_images", "保存并查看前后状态图像", '''Path("images").mkdir(exist_ok=True)
for side in ("before", "after"):
    state = getattr(sample, side)
    for kind, doc in (("schematic", state.schematics[0]), ("pcb", state.pcbs[0])):
        target = Path("images") / f"{side}-{kind}.png"
        doc.image.save(target)
        print(target, doc.title, doc.image.size)'''),
    ("added", "查看最后一对新增的文档", '''last = pairs[-1]
for group in ("schematics", "pcbs"):
    before = getattr(last.before, group)
    after = getattr(last.after, group)
    old_ids = {doc.id for doc in before}
    print(group, len(before), "->", len(after))
    for doc in after:
        if doc.id not in old_ids:
            target = Path("images") / f"added-{doc.kind}.png"
            doc.image.save(target)
            print("  added:", doc.id, doc.title, "->", target)'''),
    ("export", "运行真实 CLI 导出", None),
    ("jsonl", "打开实际 JSONL 结果", '''root = Path("training-preview")
rows = [json.loads(line) for line in (root / "samples.jsonl").read_text().splitlines()]
build = json.loads((root / "build.json").read_text())
print("samples.jsonl:", len(rows), "training pairs")
for folder in ("projects", "documents", "records", "images"):
    print(folder + "/:", len(list((root / folder).iterdir())), "files")
print("exclusions.jsonl:", len((root / "exclusions.jsonl").read_text().splitlines()), "rows")
row = rows[0]
print(json.dumps({
    "task": row["task"],
    "before": row["before"]["revision_id"],
    "after": row["after"]["revision_id"],
    "parent_is_explicit": row["provenance"]["parent_is_explicit"],
    "all_images_available": row["quality"]["all_images_available"],
}, indent=2))'''),
    ("jsonl_paths", "每份文档可追溯到原件与图像", '''doc = rows[0]["after"]["schematics"][0]
print(json.dumps({key: doc[key] for key in ("document_id", "title", "file", "data_file")}, indent=2))
print("image path:", doc["image"]["path"])
print("image exists:", (root / doc["image"]["path"]).is_file())
print("build state:", build["state"])'''),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="Private work directory for decrypted export")
    parser.add_argument("--out", type=Path, required=True, help="Public capture output directory")
    args = parser.parse_args()
    for name in ("PCB_DATASET_KEY", "PCB_DATASET_CACHE", "AGE_BIN"):
        if not os.environ.get(name):
            parser.error(f"Set {name} without printing its value")
    args.work = args.work.resolve()
    args.out = args.out.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    args.work.chmod(0o700)
    args.out.mkdir(parents=True, exist_ok=True)
    if (args.work / "training-preview").exists():
        parser.error("Use a fresh --work directory so the CLI really creates a new export")
    code_root = Path(__file__).resolve().parents[2]
    git_revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=code_root, text=True).strip()
    os.chdir(args.work)
    environment = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "sdk_git_revision": git_revision,
        "python": platform.python_version(),
        "capture_mode": "Real SDK/CLI execution log replay; not a desktop screen recording",
        "cache_mode": "Existing verified local cache; not a first-download speed benchmark",
        "private_configuration": "Key, cache and age paths supplied through environment variables; values omitted",
    }
    namespace = {"__name__": "__demo__"}
    raw_steps = []
    start = time.perf_counter()
    for name, title, code in STEPS:
        began = time.perf_counter()
        stream = io.StringIO()
        status = 0
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            try:
                if code is None:
                    code = ('python3.13 -m pcbdata.cli export-pairs --release preview \\\n'
                            '  --identity "$PCB_DATASET_KEY" --cache-dir "$PCB_DATASET_CACHE" \\\n'
                            '  --age "$AGE_BIN" --out ./training-preview')
                    command = [sys.executable, "-m", "pcbdata.cli", "export-pairs", "--release", "preview",
                               "--identity", os.environ["PCB_DATASET_KEY"],
                               "--cache-dir", os.environ["PCB_DATASET_CACHE"], "--age", os.environ["AGE_BIN"],
                               "--out", "./training-preview"]
                    result = subprocess.run(command, capture_output=True, text=True)
                    print(result.stdout, end="")
                    print(result.stderr, end="")
                    status = result.returncode
                else:
                    exec(compile(code, f"<demo:{name}>", "exec"), namespace)
            except Exception:
                traceback.print_exc()
                status = 1
        entry = {"id": name, "title": title, "command_kind": "shell" if name == "export" else "python",
                 "code": code, "output": stream.getvalue(), "exit_code": status,
                 "started_seconds": began - start, "elapsed_seconds": time.perf_counter() - began}
        raw_steps.append(entry)
        # Progress deliberately contains no key/private path values.
        print(f"{name}: exit={status}, elapsed={entry['elapsed_seconds']:.3f}s", flush=True)
        if status:
            break
    raw_record = dict(environment, steps=raw_steps)
    raw_path = args.work / "raw-session.json"
    raw_path.write_text(json.dumps(raw_record, ensure_ascii=False, indent=2) + "\n")
    raw_path.chmod(0o600)
    text = json.dumps(raw_record, ensure_ascii=False, indent=2)
    redactions = {}
    for name in ("PCB_DATASET_KEY", "PCB_DATASET_CACHE", "AGE_BIN"):
        value = os.environ[name]
        count = text.count(value)
        if count:
            redactions[name] = count
            text = text.replace(value, f"${name}")
    for value, replacement in ((str(args.work), "$DEMO_WORK"), (str(code_root), "$SDK_REPO")):
        count = text.count(value)
        if count:
            redactions[replacement] = count
            text = text.replace(value, replacement)
    record = json.loads(text)
    record["path_redactions"] = redactions
    record["raw_log_sha256"] = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    image_dir = args.out / "demo-images"
    image_dir.mkdir(exist_ok=True)
    artifacts = []
    for source in sorted((args.work / "images").glob("*.png")):
        target = image_dir / source.name
        shutil.copyfile(source, target)
        artifacts.append({"path": "demo-images/" + source.name, "bytes": target.stat().st_size,
                          "sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
    record["images"] = artifacts
    if all(step["exit_code"] == 0 for step in raw_steps):
        exported = args.work / "training-preview" / "samples.jsonl"
        record["export"] = {"samples_jsonl_sha256": hashlib.sha256(exported.read_bytes()).hexdigest(),
                            "samples_jsonl_bytes": exported.stat().st_size,
                            "rows": len(exported.read_text().splitlines())}
    (args.out / "demo-session.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    transcript = []
    for step in record["steps"]:
        transcript.append(f"## {step['title']}\n\n{step['code']}\n\n{step['output']}\n"
                          f"[exit={step['exit_code']}; elapsed={step['elapsed_seconds']:.3f}s]\n")
    (args.out / "demo-transcript.txt").write_text("\n".join(transcript))
    if not all(step["exit_code"] == 0 for step in raw_steps):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
