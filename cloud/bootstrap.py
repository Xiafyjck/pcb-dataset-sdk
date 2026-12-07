"""Boot an immutable source checkout inside a Trisol custom task."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tarfile
import urllib.request

AGE_URL = "https://github.com/FiloSottile/age/releases/download/v1.4.0/age-v1.4.0-linux-amd64.tar.gz"
AGE_SHA256 = "63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd"


def cuda_python():
    candidates = [os.environ.get("PCB_CUDA_PYTHON", ""), sys.executable,
                  "/opt/venv/bin/python", "/opt/conda/bin/python",
                  "/usr/local/bin/python", "/usr/local/bin/python3"]
    for executable in dict.fromkeys(candidates):
        if not Path(executable).is_file():
            continue
        check = subprocess.run(
            [executable, "-c", "import torch; assert torch.cuda.is_available()"],
            capture_output=True, timeout=45,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        )
        if check.returncode == 0:
            return executable
    raise RuntimeError("No CUDA-enabled Python interpreter found in the selected image")


def main():
    def terminate(signum, _frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate)
    signal.signal(signal.SIGINT, terminate)
    root = Path(os.environ.get("PCB_WORK_DIR", "/trisol/output/pcb-publish"))
    root.mkdir(parents=True, exist_ok=True)
    commit = os.environ["PCB_CODE_COMMIT"]
    if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
        raise ValueError("PCB_CODE_COMMIT must be a full commit SHA")
    archive_url = f"https://codeload.github.com/Xiafyjck/pcb-dataset-sdk/tar.gz/{commit}"
    with urllib.request.urlopen(archive_url, timeout=120) as response:
        source_bytes = response.read()
    code = root / "code" / commit
    if not code.exists():
        code.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(source_bytes), mode="r:gz") as archive:
            for member in archive:
                parts = member.name.split("/")[1:]
                if not parts or member.isdir():
                    continue
                if not member.isfile() or any(x in ("", ".", "..") for x in parts):
                    raise ValueError("Unexpected code archive member")
                target = code.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as stream, target.open("xb") as output:
                    shutil.copyfileobj(stream, output)
    tools = root / "tools"
    tools.mkdir(exist_ok=True)
    age = tools / "age"
    if not age.exists():
        with urllib.request.urlopen(AGE_URL, timeout=120) as response:
            age_bytes = response.read()
        if hashlib.sha256(age_bytes).hexdigest() != AGE_SHA256:
            raise ValueError("age release checksum mismatch")
        with tarfile.open(fileobj=io.BytesIO(age_bytes), mode="r:gz") as archive:
            age.write_bytes(archive.extractfile("age/age").read())
        age.chmod(0o700)
    env = os.environ.copy()
    env["PATH"] = str(tools) + os.pathsep + env.get("PATH", "")
    dependencies = root / "python-dependencies"
    env["PYTHONPATH"] = os.pathsep.join([str(code / "src"), str(dependencies)])
    env["PCB_WORK_DIR"] = str(root)
    env["MODELSCOPE_CACHE"] = str(root / "hub-cache")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Measured on this project: direct HTTPS to ModelScope is much faster than
    # the generic outbound proxy. Keep the proxy for unrelated destinations.
    bypass = env.get("NO_PROXY", env.get("no_proxy", "")).split(",")
    bypass.extend(["modelscope.cn", ".modelscope.cn", ".aliyuncs.com"])
    env["NO_PROXY"] = env["no_proxy"] = ",".join(dict.fromkeys(x for x in bypass if x))
    env.setdefault("MODELSCOPE_DOWNLOAD_PARALLEL_THRESHOLD_MB", "64")
    env.setdefault("MODELSCOPE_DOWNLOAD_PART_SIZE_MB", "32")
    # Packages already read back concurrently. Avoid multiplying each fresh
    # immutable snapshot into eight additional Range requests per package.
    env.setdefault("MODELSCOPE_DOWNLOAD_PARALLEL_WORKERS", "1")
    env["TQDM_DISABLE"] = "1"
    # Upload state must survive process restarts on PFS, unlike ephemeral /tmp.
    python = cuda_python()
    print(json.dumps({"event": "runtime_selected", "python": python}), flush=True)
    installed = dependencies / ".modelscope-hub-0.7.2-ready"
    if not installed.exists():
        subprocess.run([python, "-m", "pip", "install", "--no-cache-dir", "--target", str(dependencies),
                        "modelscope-hub==0.7.2"], check=True, stdout=subprocess.DEVNULL,
                       env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        installed.touch()
    child = subprocess.Popen([python, "-u", str(code / "cloud/keepalive.py")], env=env)
    try:
        mode = os.environ.get("PCB_PIPELINE_MODE", "inspect")
        entrypoints = {"inspect": "inspect_samples.py", "publish": "publish_dataset.py"}
        if mode not in entrypoints:
            raise ValueError("Unsupported PCB_PIPELINE_MODE")
        command = [python, "-u", str(code / "cloud" / entrypoints[mode])]
        result = subprocess.run(command, env=env)
        if child.poll() is not None and child.returncode:
            raise RuntimeError("GPU keepalive failed")
        raise SystemExit(result.returncode)
    finally:
        child.terminate()
        try:
            child.wait(timeout=15)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


if __name__ == "__main__":
    main()
