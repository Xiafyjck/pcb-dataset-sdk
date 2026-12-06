import hashlib
import json
from pathlib import Path
import subprocess
import tarfile

from .source import sha256_file


def object_batches(objects, target_bytes=512 * 1024 * 1024):
    batch, size, theme = [], 0, None
    for obj in objects:
        if batch and (obj["theme"] != theme or size + obj["bytes"] > target_bytes):
            yield theme, batch
            batch, size = [], 0
        theme = obj["theme"]
        batch.append(obj)
        size += obj["bytes"]
    if batch:
        yield theme, batch


def encrypt_objects(objects, output_dir, recipient_file, age="age"):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    description = [(x["sha256"], x["bytes"]) for x in objects]
    package_id = hashlib.sha256(json.dumps(description, separators=(",", ":")).encode()).hexdigest()
    cipher = output_dir / (package_id + ".tar.age")
    receipt = output_dir / (package_id + ".json")
    if cipher.exists() and receipt.exists():
        previous = json.loads(receipt.read_text())
        if cipher.stat().st_size == previous["cipher_bytes"] and sha256_file(cipher) == previous["cipher_sha256"]:
            return cipher, previous
        raise ValueError("Existing ciphertext does not match its packaging receipt")
    partial = cipher.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    with subprocess.Popen([age, "-e", "-R", str(recipient_file), "-o", str(partial)],
                          stdin=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            with tarfile.open(fileobj=proc.stdin, mode="w|") as archive:
                for obj in objects:
                    path = Path(obj["local_path"])
                    if path.stat().st_size != obj["bytes"] or sha256_file(path) != obj["sha256"]:
                        raise ValueError("Object bytes changed before encryption")
                    member = tarfile.TarInfo("objects/" + obj["sha256"])
                    member.size = obj["bytes"]
                    member.mode = 0o600
                    with path.open("rb") as source:
                        archive.addfile(member, source)
            proc.stdin.close()
            error = proc.stderr.read()
            if proc.wait() != 0:
                raise RuntimeError("age encryption failed")
        finally:
            if proc.poll() is None:
                proc.kill()
            if not proc.stdin.closed:
                proc.stdin.close()
            proc.stderr.close()
    partial.replace(cipher)
    result = {"package_id": package_id, "cipher_bytes": cipher.stat().st_size,
              "cipher_sha256": sha256_file(cipher), "object_count": len(objects)}
    receipt.write_text(json.dumps(result, sort_keys=True))
    return cipher, result
