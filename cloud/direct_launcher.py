"""Detached launcher for an existing authorized Bohrium development task.

Only public configuration is supplied by the caller. Vault values are captured
inside this process, never passed through the remote exec command or logs.
"""
import datetime
import fcntl
import json
import os
from pathlib import Path
import subprocess
import urllib.request


def main():
    root = Path(os.environ.get("PCB_WORK_DIR", "/trisol/output/pcb-publication"))
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    state = root / "state"
    state.mkdir(exist_ok=True, mode=0o700)
    with (state / "launcher.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("A publication process already owns this workspace") from None
        commit = os.environ["PCB_CODE_COMMIT"]
        if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
            raise ValueError("Expected full Git commit SHA")
        status = {"pid": os.getpid(), "commit": commit, "phase": "starting",
                  "mode": os.environ.get("PCB_PIPELINE_MODE", "inspect"),
                  "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}
        status_path = state / "launcher.json"

        def record(phase):
            status["phase"] = phase
            temporary = status_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(status, ensure_ascii=False, indent=2))
            temporary.replace(status_path)

        record("retrieving_credentials")
        bohr = os.environ.get("PCB_BOHR", "bohr")
        response = subprocess.run(
            [bohr, "trisol", "vault", "reveal", os.environ["PCB_VAULT_GROUP"],
             "--show-values", "-o", "json"], capture_output=True, timeout=90,
        )
        if response.returncode:
            record("credential_failed")
            raise RuntimeError("Could not access the publication Vault group")
        try:
            values = {item["key"]: item["value"] for item in json.loads(response.stdout)["items"]}
            for name in ("PCB_SOURCE_IDENTITY", "MODELSCOPE_API_TOKEN"):
                if not isinstance(values.get(name), str) or not values[name]:
                    raise ValueError("Missing credential")
                os.environ[name] = values[name]
        except (KeyError, ValueError, TypeError):
            record("credential_failed")
            raise RuntimeError("Unexpected Vault response structure") from None
        del response, values
        record("running")
        url = f"https://raw.githubusercontent.com/Xiafyjck/pcb-dataset-sdk/{commit}/cloud/bootstrap.py"
        try:
            with urllib.request.urlopen(url, timeout=120) as response:
                program = response.read()
            namespace = {"__name__": "pcb_cloud_bootstrap"}
            exec(compile(program, "cloud/bootstrap.py", "exec"), namespace)
            namespace["main"]()
        except SystemExit as result:
            record("succeeded" if result.code in (None, 0) else "failed")
            raise
        except BaseException:
            record("failed")
            raise
        finally:
            for name in ("PCB_SOURCE_IDENTITY", "MODELSCOPE_API_TOKEN"):
                os.environ.pop(name, None)


if __name__ == "__main__":
    main()
