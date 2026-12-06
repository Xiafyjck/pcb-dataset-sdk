"""Authenticate whole age volumes before exposing extracted members."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import tempfile

from .source import sha256_file


def safe_relative(name):
    # Reject aliases as well as traversal so restored provenance is unambiguous.
    parts = name.split("/")
    if (not name or name.startswith("/") or "\\" in name or "\x00" in name
            or any(p in ("", ".", "..") for p in parts)):
        raise ValueError(f"Unsafe archive member: {name!r}")
    return Path(*PurePosixPath(name).parts)


def decrypt_volume(cipher, row, identity, destination, age="age"):
    cipher, destination = Path(cipher), Path(destination)
    if cipher.stat().st_size != row["bytes"] or sha256_file(cipher) != row["sha256"]:
        raise ValueError(f"Ciphertext verification failed: {row['path']}")
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".decrypt-", dir=destination.parent) as temporary:
        stage = Path(temporary) / "files"
        stage.mkdir()
        inventory = []
        seen = set()
        # A private temporary identity file is supplied by the caller, never argv contents.
        with subprocess.Popen([age, "-d", "-i", str(Path(identity).resolve()), str(cipher)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                with tarfile.open(fileobj=proc.stdout, mode="r|") as tar:
                    for member in tar:
                        if not member.isfile() or member.sparse is not None:
                            raise ValueError(f"Unsupported archive member type: {member.name!r}")
                        relative = safe_relative(member.name)
                        if member.name in seen:
                            raise ValueError(f"Duplicate member path within source volume: {member.name!r}")
                        seen.add(member.name)
                        target = stage / relative
                        target.parent.mkdir(parents=True, exist_ok=True)
                        digest = hashlib.sha256()
                        size = 0
                        with tar.extractfile(member) as source, target.open("xb") as output:
                            for chunk in iter(lambda: source.read(4 * 1024 * 1024), b""):
                                digest.update(chunk)
                                size += len(chunk)
                                output.write(chunk)
                        if size != member.size:
                            raise ValueError(f"Truncated tar member: {member.name}")
                        inventory.append({"source_path": member.name, "sha256": digest.hexdigest(),
                                          "bytes": size, "tar_metadata": {
                                              "mode": member.mode, "uid": member.uid, "gid": member.gid,
                                              "uname": member.uname, "gname": member.gname,
                                              "mtime": member.mtime, "pax_headers": member.pax_headers}})
                # Tar's end markers precede age's final authentication tag.
                while proc.stdout.read(4 * 1024 * 1024):
                    pass
                error = proc.stderr.read()
                if proc.wait() != 0:
                    raise ValueError("Whole-volume age authentication failed")
                if not inventory:
                    raise ValueError("Empty source volume")
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.stdout.close()
                proc.stderr.close()
        (Path(temporary) / "inventory.json").write_text(
            json.dumps(inventory, ensure_ascii=False), encoding="utf-8")
        stage.rename(destination)
    return inventory
