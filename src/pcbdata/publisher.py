"""Resumable encrypted publication with readback before source completion."""
import concurrent.futures
from contextlib import contextmanager
import datetime
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time

from .archive import decrypt_volume
from .catalog import Catalog
from .pack import encrypt_objects, object_batches
from .relations import extract_relations, volume_id
from .source import sha256_file, source_volumes


@contextmanager
def publication_stage(stage, source, **details):
    """Expose wall time without logging file contents or credentials."""
    started = time.monotonic()
    base = {"stage": stage, "source": source, **details}
    print(json.dumps({"event": "stage_start", "at": time.time(), **base}), flush=True)
    outcome = "failed"
    try:
        yield
        outcome = "complete"
    finally:
        print(json.dumps({"event": "stage_end", "at": time.time(), **base,
                          "outcome": outcome, "seconds": round(time.monotonic() - started, 3)}), flush=True)


class SourceDownloadError(RuntimeError):
    """A bounded Wenyon download attempt failed; retained bytes may be resumed."""


def rate_limit_delay(error):
    """Honor the server's 429 delay, including commit-policy ServerError."""
    if getattr(error, "status_code", None) != 429:
        return None
    body = getattr(error, "response_body", None)
    message = body.get("Message", body.get("message", "")) if isinstance(body, dict) else str(error)
    delays = []
    header = getattr(error, "retry_after", None)
    try:
        if header is not None and math.isfinite(float(header)):
            delays.append(max(0, float(header)))
    except (ValueError, TypeError):
        pass
    match = re.search(r"try again after\s+(\d+(?:\.\d+)?)\s+seconds", message, re.IGNORECASE)
    if match:
        delays.append(float(match[1]))
    return max(delays or [60])


def retryable_publication(error):
    if isinstance(error, ValueError):
        return False  # Integrity/format failures are never availability retries.
    if isinstance(error, SourceDownloadError):
        return True
    if isinstance(error, sqlite3.OperationalError):
        return getattr(error, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
    return retryable_readback(error)


def retryable_readback(error):
    body = getattr(error, "response_body", None)
    code = body.get("Code", body.get("code")) if isinstance(body, dict) else None
    # Observed on freshly committed files: this download failure is reported
    # as HTTP 400, which the Hub SDK otherwise treats as a permanent input error.
    transient_download = getattr(error, "status_code", None) == 400 and str(code) == "10020101009"
    return (transient_download or getattr(error, "status_code", None) == 404 or
            getattr(error, "retryable", False) or type(error).__name__ in
            ("NotExistError", "NotFoundError", "NetworkError", "ServerError", "RequestTimeoutError"))


def fetch_source(row, root, bohr="bohr", mounts=None):
    ref = f"{row['dataset']}:{row['version']}"
    if mounts and ref in mounts:
        path = Path(mounts[ref]) / row["path"]
    else:
        folder = Path(root) / "source-cache" / f"{row['dataset']}-v{row['version']}"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / row["path"]
        if not path.exists() or path.stat().st_size != row["bytes"] or sha256_file(path) != row["sha256"]:
            print(json.dumps({"event": "download_start", "volume": row["path"], "bytes": row["bytes"]}), flush=True)
            env = {k: v for k, v in os.environ.items() if k not in ("PCB_SOURCE_IDENTITY", "MODELSCOPE_API_TOKEN")}
            for attempt in range(4):
                result = subprocess.run([bohr, "--no-interactive", "wenyon", "dataset", "download", row["dataset"],
                                         "--version", str(row["version"]), "--paths", row["path"],
                                         "--output-dir", str(folder), "--output", "json"], capture_output=True, env=env)
                if not result.returncode:
                    break
                if result.returncode != 1:
                    raise RuntimeError(f"Wenyon download rejected: {row['path']} (exit {result.returncode})")
                if attempt == 3:
                    raise SourceDownloadError(f"Wenyon download failed after 4 attempts: {row['path']} (exit {result.returncode})")
                # Wenyon resumes partial files and verifies them against its
                # manifest; our independent pinned hash check below still applies.
                print(json.dumps({"event": "source_download_retry", "volume": row["path"],
                                  "attempt": attempt + 2, "exit_code": result.returncode}), flush=True)
                time.sleep(min(30, 2 ** attempt))
    if not path.is_file() or path.stat().st_size != row["bytes"] or sha256_file(path) != row["sha256"]:
        raise ValueError(f"Pinned source checksum mismatch: {row['path']}")
    return path


class Publisher:
    def __init__(self, root, indexes, recipient, identity, owner="Mask2X", release="20261206-v1", api=None,
                 staging_dir=None):
        self.root, self.indexes = Path(root), Path(indexes)
        self.identity, self.recipient = Path(identity), Path(recipient)
        self.owner, self.release = owner, release
        self.work = self.root / "publication" / release
        self.work.mkdir(parents=True, exist_ok=True)
        self.staging_root = Path(staging_dir) / release if staging_dir else None
        if self.staging_root:
            self.staging_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.catalog = Catalog(self.work / "catalog.sqlite")
        if api is None:
            from modelscope_hub import HubApi
            api = HubApi()
        self.api = api
        self.control_repo = owner + "/pcb-raw-materials"
        self.prefix = "runs/" + release
        self._guard_commit_requests()

    def _guard_commit_requests(self):
        # Pinned modelscope-hub 0.7.2 maps commit-policy 429 to ServerError,
        # losing Retry-After handling and potentially splitting/retrying the
        # batch internally. Intercept this instance's commit boundary so the
        # first 429 waits before the SDK can issue another commit request.
        client = getattr(getattr(self.api, "uploader", None), "_client", None)
        if client is not None:
            commit = client.create_commit
            def guarded_commit(**kwargs):
                return self.hub_write(kwargs["repo_id"], lambda: commit(**kwargs))
            client.create_commit = guarded_commit

    def wait_for_hub_quota(self):
        path = self.work / "hub-rate-limit.json"
        if not path.exists():
            return
        quota = json.loads(path.read_text())
        deadline = float(quota["not_before"])
        if deadline > time.time():
            print(json.dumps({"event": "hub_rate_limit_wait", **quota}), flush=True)
        while time.time() < deadline:
            now = time.time()
            status = {"phase": "waiting", "reason": "hub_rate_limit", "repo_id": quota["repo_id"],
                      "next_attempt_at": datetime.datetime.fromtimestamp(deadline, datetime.timezone.utc).isoformat(),
                      "remaining_seconds": math.ceil(deadline - now), "heartbeat_at": now}
            temporary = self.work / "retry-state.tmp"
            temporary.write_text(json.dumps(status))
            temporary.replace(self.work / "retry-state.json")
            time.sleep(min(30, max(0, deadline - time.time())))
        path.unlink(missing_ok=True)
        retry = self.work / "retry-state.json"
        if retry.exists() and json.loads(retry.read_text()).get("reason") == "hub_rate_limit":
            retry.unlink()

    def hub_write(self, repo, operation):
        # A quota window can be hours. It must not consume the short transient
        # retry budget or cause new requests before the server's deadline.
        while True:
            self.wait_for_hub_quota()
            try:
                return operation()
            except Exception as error:
                delay = rate_limit_delay(error)
                if delay is None:
                    raise
                quota = {"repo_id": repo, "not_before": time.time() + delay + 5,
                         "server_retry_after_seconds": delay, "error_type": type(error).__name__}
                temporary = self.work / "hub-rate-limit.tmp"
                temporary.write_text(json.dumps(quota))
                temporary.replace(self.work / "hub-rate-limit.json")
                print(json.dumps({"event": "hub_rate_limit_scheduled", **quota}), flush=True)

    def upload_verified(self, path, repo, remote):
        path = Path(path)
        size, digest = path.stat().st_size, sha256_file(path)
        expected = {"repo_id": repo, "path": remote, "sha256": digest, "bytes": size}
        key = hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest()
        receipts = self.work / "metadata-upload-receipts"
        receipts.mkdir(exist_ok=True)
        receipt = receipts / (key + ".json")
        if receipt.exists():
            reference = json.loads(receipt.read_text())
            if any(reference.get(k) != v for k, v in expected.items()) or not reference.get("revision"):
                raise ValueError("Metadata upload receipt does not match local bytes")
        else:
            result = self.hub_write(repo, lambda: self.api.upload_file(
                repo, "dataset", path, remote, revision="master",
                commit_message=f"Publish verified PCB artifact {path.name}", disable_tqdm=True))
            commit = result.get("commit_id")
            if not isinstance(commit, str) or not commit:
                raise RuntimeError("Upload returned no immutable commit ID")
            reference = dict(expected, revision=commit)
            temporary = receipt.with_suffix(".tmp")
            temporary.write_text(json.dumps(reference))
            temporary.replace(receipt)
        return self.readback_verified(reference)

    def readback_verified(self, reference, ready_timeout=None):
        with tempfile.TemporaryDirectory(prefix="readback-", dir=self.work) as temporary:
            timeout = float(os.environ.get("PCB_READBACK_READY_TIMEOUT", "600")) if ready_timeout is None else ready_timeout
            deadline = time.monotonic() + timeout
            delay = max(0.05, float(os.environ.get("PCB_READBACK_RETRY_BASE_SECONDS", "2")))
            attempt = 0
            while True:
                try:
                    received = self.api.download_file(reference["repo_id"], "dataset", reference["path"],
                                                      revision=reference["revision"], local_dir=temporary, force=True,
                                                      expected_sha256=reference["sha256"], file_size=reference["bytes"])
                    if Path(received).stat().st_size != reference["bytes"] or sha256_file(received) != reference["sha256"]:
                        raise ValueError("Uploaded artifact failed independent readback")
                    break
                except Exception as error:
                    # Only a newly uploaded artifact gets this visibility grace
                    # period. Hash mismatches never count as successful reads.
                    remaining = deadline - time.monotonic()
                    if not retryable_readback(error) or remaining <= 0:
                        raise
                    attempt += 1
                    print(json.dumps({"event": "readback_retry", "path": reference["path"],
                                      "revision": reference["revision"], "attempt": attempt,
                                      "error_type": type(error).__name__}), flush=True)
                    retry_after = getattr(error, "retry_after", None)
                    pause = max(delay, retry_after) if isinstance(retry_after, (int, float)) else delay
                    time.sleep(min(pause, remaining))
                    delay = min(30, delay * 2)
        return reference

    def publish_objects(self, row):
        sid = volume_id(row)
        target = int(os.environ.get("PCB_SHARD_BYTES", str(512 * 1024 * 1024)))
        parallel = max(1, min(8, int(os.environ.get("PCB_PACKAGE_WORKERS", "4"))))
        batches = list(object_batches(self.catalog.pending_objects(row), target))

        def encrypt(batch):
            theme, objects = batch
            cipher, receipt = encrypt_objects(objects, self.work / "packages" / theme, self.recipient)
            return theme, objects, cipher, receipt

        groups = {}
        with publication_stage("encrypt_packages", row["path"], packages=len(batches)):
            with concurrent.futures.ThreadPoolExecutor(max_workers=parallel) as pool:
                for theme, objects, cipher, receipt in pool.map(encrypt, batches):
                    groups.setdefault(theme, []).append((objects, cipher, receipt))
        for theme, packages in groups.items():
            repo = self.owner + "/" + theme
            with publication_stage("upload_packages", row["path"], theme=theme,
                                   bytes=sum(r["cipher_bytes"] for _, _, r in packages)):
                self.hub_write(repo, lambda: self.api.upload_folder(repo, "dataset", self.work / "packages" / theme,
                                       path_in_repo=f"{self.prefix}/shards", revision="master",
                                       allow_patterns=[cipher.name for _, cipher, _ in packages],
                                       max_workers=parallel, use_cache=True, disable_tqdm=True, sync_remote_repo=False,
                                       tracker_path=str(self.work / f"upload-{sid}-{theme}.json"),
                                       commit_message=f"Publish encrypted source packages for {row['path']}"))
            # This small receipt creates one immutable snapshot after every blob
            # commit, including an all-cached retry of upload_folder.
            seal = self.work / f"seal-{sid}-{theme}.json"
            pending = packages
            snapshot_attempts = max(1, min(8, int(os.environ.get("PCB_READBACK_SNAPSHOT_ATTEMPTS", "4"))))
            ready_timeout = float(os.environ.get("PCB_PACKAGE_SNAPSHOT_TIMEOUT", "120"))
            for attempt in range(snapshot_attempts):
                seal.write_text(json.dumps({"source_id": sid, "packages": [r for _, _, r in packages],
                                            "verification_snapshot": time.time_ns()}))
                anchor = self.upload_verified(seal, repo, f"{self.prefix}/seals/{sid}-{theme}.json")
                references = []
                for objects, cipher, receipt in pending:
                    reference = {"repo_id": repo, "revision": anchor["revision"],
                                 "path": f"{self.prefix}/shards/{cipher.name}",
                                 "sha256": receipt["cipher_sha256"], "bytes": receipt["cipher_bytes"],
                                 "cipher_sha256": receipt["cipher_sha256"], "cipher_bytes": receipt["cipher_bytes"],
                                 "encryption": "age-v1"}
                    references.append((objects, cipher, receipt, reference))
                failed = []
                with concurrent.futures.ThreadPoolExecutor(max_workers=parallel) as pool:
                    futures = {pool.submit(self.readback_verified, ref, ready_timeout): (objects, cipher, receipt)
                               for objects, cipher, receipt, ref in references}
                    for future in concurrent.futures.as_completed(futures):
                        objects, cipher, receipt = futures[future]
                        try:
                            location = future.result()
                        except Exception as error:
                            failed.append(((objects, cipher, receipt), error))
                            continue
                        with publication_stage("record_package_locations", row["path"], objects=len(objects)):
                            self.catalog.locate(objects, location)
                        print(json.dumps({"event": "shard_verified", "source": row["path"], "repo": repo,
                                          "bytes": location["bytes"], "objects": len(objects)}), flush=True)
                        cipher.unlink()
                        (cipher.parent / (receipt["package_id"] + ".json")).unlink(missing_ok=True)
                if not failed:
                    break
                permanent = [error for _, error in failed if not retryable_readback(error)]
                if permanent or attempt + 1 == snapshot_attempts:
                    raise (permanent or [failed[0][1]])[0]
                # Some immutable snapshots keep returning a download business
                # error after the same bytes become readable at a later commit.
                # Select a fresh snapshot, then fully verify the unchanged
                # ciphertext before recording that exact commit in the catalog.
                pending = [package for package, _ in failed]
                print(json.dumps({"event": "readback_snapshot_retry", "source": row["path"],
                                  "previous_revision": anchor["revision"], "packages": len(pending),
                                  "attempt": attempt + 2}), flush=True)

    def prepare(self, row, cipher):
        """Authenticate and parse one volume without touching the shared catalog."""
        started = time.monotonic()
        sid = volume_id(row)
        folder = self.work / "volumes" / sid
        legacy = folder / "files"
        unpacked = (self.staging_root / sid / "files"
                    if self.staging_root and not legacy.exists() else legacy)
        inventory_path = folder / "inventory.json"
        folder.mkdir(parents=True, exist_ok=True)
        unpacked.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Only abandoned extraction scratch directories in this source's own
        # workspace; the verified original ciphertext remains in source-cache.
        for abandoned in unpacked.parent.glob(".decrypt-*"):
            if abandoned.is_dir() and not abandoned.is_symlink():
                shutil.rmtree(abandoned)
        if inventory_path.exists() and unpacked.exists():
            inventory = json.loads(inventory_path.read_text())
            for entry in inventory:
                path = unpacked / entry["source_path"]
                if path.stat().st_size != entry["bytes"] or sha256_file(path) != entry["sha256"]:
                    raise ValueError("Staged source bytes changed")
        else:
            if unpacked.exists():
                # Only this source's uncommitted extraction cache; originals remain in Wenyon.
                shutil.rmtree(unpacked)
            inventory = decrypt_volume(cipher, row, self.identity, unpacked)
            temporary = inventory_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(inventory, ensure_ascii=False))
            temporary.replace(inventory_path)
        facts, issues = extract_relations(unpacked, inventory, row)
        print(json.dumps({"event": "source_prepared", "source": row["path"], "files": len(inventory),
                          "seconds": round(time.monotonic() - started, 3)}), flush=True)
        return {"source_id": sid, "cipher": cipher, "folder": folder, "unpacked": unpacked,
                "inventory": inventory, "facts": facts, "issues": issues}

    def process(self, row, cipher, prepared=None):
        if self.catalog.completed(row):
            return
        prepared = prepared or self.prepare(row, cipher)
        sid = volume_id(row)
        if prepared["source_id"] != sid:
            raise ValueError("Prepared volume does not match its source")
        folder, unpacked = prepared["folder"], prepared["unpacked"]
        inventory, facts, issues = prepared["inventory"], prepared["facts"], prepared["issues"]
        with publication_stage("catalog_ingest", row["path"], files=len(inventory), facts=len(facts)):
            self.catalog.ingest(row, unpacked, inventory, facts, issues)
        with publication_stage("publish_objects", row["path"]):
            self.publish_objects(row)
        with publication_stage("build_manifest", row["path"]):
            document = self.catalog.volume_document(row)
        manifest = folder / "manifest.json.gz"
        # mtime=0 makes metadata output stable; all original metadata is inside occurrences/objects.
        manifest.write_bytes(gzip.compress(json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))
        with publication_stage("publish_manifest", row["path"]):
            location = self.upload_verified(manifest, self.control_repo, f"{self.prefix}/volumes/{sid}.json.gz")
        marker = {"source_id": sid, "source": row, "manifest": location,
                  "files": len(inventory), "plaintext_bytes": sum(x["bytes"] for x in inventory),
                  "issues": len(issues)}
        marker_path = folder / "complete.json"
        marker_path.write_text(json.dumps(marker, ensure_ascii=False))
        with publication_stage("complete_source", row["path"]):
            self.upload_verified(marker_path, self.control_repo, f"{self.prefix}/completed/{sid}.json")
            self.catalog.complete(row, marker)
        with publication_stage("remove_staging", row["path"]):
            shutil.rmtree(unpacked)
        if unpacked.parent != folder:
            try:
                unpacked.parent.rmdir()
            except OSError:
                pass
        try:
            Path(cipher).relative_to(self.root / "source-cache")
        except ValueError:
            pass
        else:
            Path(cipher).unlink()
        with publication_stage("catalog_statistics", row["path"]):
            statistics = self.catalog.statistics()
        print(json.dumps({"event": "source_complete", "volume": row["path"],
                          "statistics": statistics}), flush=True)
        (self.work / "progress.json").write_text(json.dumps(statistics))

    def export_release(self, expected):
        # Independently recount once at export, rather than scanning every
        # growing index after each source volume.
        with publication_stage("audit_catalog_statistics", self.release):
            self.catalog.statistics(audit=True)
        catalog_dir = self.work / "export"
        if catalog_dir.exists():
            shutil.rmtree(catalog_dir)
        entity_count = self.catalog.export(catalog_dir)
        result = self.hub_write(self.control_repo, lambda: self.api.upload_folder(self.control_repo, "dataset", catalog_dir,
                                       path_in_repo=f"{self.prefix}/catalog", revision="master", max_workers=6,
                                       use_cache=True, disable_tqdm=True, sync_remote_repo=False,
                                       tracker_path=str(self.work / "catalog-upload.json"),
                                       commit_message="Publish PCB project and object lookup catalogs"))
        commits = result if isinstance(result, list) else [result]
        commit = next((x.get("commit_id") for x in reversed(commits) if isinstance(x, dict) and x.get("commit_id")), None)
        # A separate, always-uploaded catalog receipt supplies the exact snapshot
        # even when resumable upload_folder has no new commits to make.
        receipt = self.work / "catalog-receipt.json"
        hashes = {str(p.relative_to(catalog_dir)): {"sha256": sha256_file(p), "bytes": p.stat().st_size}
                  for p in sorted(catalog_dir.rglob("*")) if p.is_file()}
        receipt.write_text(json.dumps({"schema_version": 1, "files": hashes}, separators=(",", ":")))
        reference = self.upload_verified(receipt, self.control_repo, f"{self.prefix}/catalog-receipt.json")
        statistics = self.catalog.statistics()
        complete = statistics["completed_volumes"] == expected
        release = {"schema_version": 1, "release_id": self.release,
                   "state": "complete" if complete else "building", "expected_volumes": expected,
                   "statistics": statistics, "entity_count": entity_count,
                   "catalog": {"repo_id": self.control_repo, "revision": reference["revision"],
                               "path_prefix": f"{self.prefix}/catalog", "receipt": reference},
                   "recipient_sha256": sha256_file(self.recipient),
                   "code_commit": os.environ.get("PCB_CODE_COMMIT"),
                   "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}
        release_path = self.work / "release.json"
        release_path.write_text(json.dumps(release, ensure_ascii=False, indent=2))
        release_ref = self.upload_verified(release_path, self.control_repo, f"releases/{self.release}.json")
        if complete:
            self.update_dataset_cards(statistics)
            self.upload_verified(release_path, self.control_repo, "latest.json")
        print(json.dumps({"event": "release_index_published", "release": release, "reference": release_ref}), flush=True)
        return release

    def update_dataset_cards(self, statistics):
        directory = Path(__file__).resolve().parents[2] / "dataset_cards"
        for theme in ("pcb-design-history", "pcb-projects", "pcb-raw-materials"):
            source = directory / (theme + ".md")
            if source.exists():
                text = source.read_text()
                text = text.replace("**状态：发布准备中。尚未声明全量数据清洗或验证完成。**",
                                    "**状态：本批交付分卷已全部处理、加密发布并通过上传回读校验。源资料的缺件和异常仍予保留。**")
                text = text.replace("当前代码正在进行云端样例验证。完整 SDK 下载、解密、按工程还原与辅助预览入口\n将与首个可用发布版本一同提供。",
                                    "SDK 提供工程和版本查询、对象下载、本地解密及 GIF 辅助预览。安装与命令见 GitHub 仓库。")
            else:
                text = "# " + theme + "\n\nEncrypted PCB content and public provenance manifests.\n"
            count, size = self.catalog.db.execute("SELECT count(*),coalesce(sum(bytes),0) FROM objects WHERE theme=?", (theme,)).fetchone()
            text += (f"\n## 发布记录\n\n- 发布 ID：`{self.release}`\n"
                     f"- 全批已处理分卷：{statistics['completed_volumes']} / 702\n"
                     f"- 本仓库存放的去重文件对象：{count:,}\n"
                     f"- 本仓库对象的原始字节数：{size:,}（不等同于密文下载量）\n"
                     "- 原始设计文件字节保持不变；相同内容的全部出现记录仍保留。\n"
                     "- 完整发布表示覆盖交付的全部分卷，不表示原站点历史或附件本来没有缺失。\n"
                     "- 质量与来源清单由发布 manifest 固定；下载内容需要单独取得 age 密钥。\n")
            card = self.work / (theme + "-README.md")
            card.write_text(text)
            self.upload_verified(card, self.owner + "/" + theme, "README.md")

    def run(self, limit=None, workers=2, mounts=None):
        if not 1 <= workers <= 8:
            raise ValueError("Expected 1–8 preparation workers")
        self.wait_for_hub_quota()
        rows = source_volumes(self.indexes)
        priority = ["pcb-v3-retrospective-2a236aca-0001.tar.age", "v3-first-000001.tar.age",
                    "pcb-v3-history-supplement-000001.tar.age", "public-products-000310.tar.age"]
        rows.sort(key=lambda r: priority.index(r["path"]) if r["path"] in priority else len(priority))
        pending = [row for row in rows if not self.catalog.completed(row)]
        if limit is not None:
            pending = pending[:limit]
        bohr = os.environ.get("PCB_BOHR", "bohr")
        def fetch_and_prepare(row):
            with publication_stage("fetch_source", row["path"], bytes=row["bytes"]):
                cipher = fetch_source(row, self.root, bohr, mounts)
            return self.prepare(row, cipher)

        # Prepare up to `workers` future volumes while the current one is
        # published. Catalog writes and deduplication remain on this thread.
        # At most workers + 1 source volumes are staged, never the TB corpus.
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            queue = []
            iterator = iter(pending)
            for _ in range(workers):
                row = next(iterator, None)
                if row:
                    queue.append((row, pool.submit(fetch_and_prepare, row)))
            while queue:
                row, future = queue.pop(0)
                prepared = self.retry_source_operation(
                    row, "prepare", lambda: pool.submit(fetch_and_prepare, row).result(), first=future.result)
                following = next(iterator, None)
                if following:
                    queue.append((following, pool.submit(fetch_and_prepare, following)))
                self.retry_source_operation(
                    row, "publish", lambda: self.process(row, prepared["cipher"], prepared=prepared))
        return self.export_release(len(rows))

    def retry_source_operation(self, row, stage, operation, first=None):
        """Keep transient remote failures from silently terminating a long run.

        Each cycle starts from durable catalog/package checkpoints. Permanent
        errors still stop immediately, and availability recovery is bounded.
        """
        attempts = max(1, min(12, int(os.environ.get("PCB_SOURCE_OPERATION_ATTEMPTS", "6"))))
        base = max(0, float(os.environ.get("PCB_SOURCE_RETRY_BASE_SECONDS", "30")))
        status_file = self.work / "retry-state.json"
        for attempt in range(attempts):
            try:
                result = (first if attempt == 0 and first is not None else operation)()
            except Exception as error:
                retry = retryable_publication(error) and attempt + 1 < attempts
                delay = min(600, base * 2 ** attempt) if retry else 0
                now = datetime.datetime.now(datetime.timezone.utc)
                status = {"phase": "waiting" if retry else "failed", "source": row["path"],
                          "stage": stage, "failed_attempt": attempt + 1, "max_attempts": attempts,
                          "error_type": type(error).__name__, "retryable": retryable_publication(error),
                          "retry_delay_seconds": delay,
                          "next_attempt_at": (now + datetime.timedelta(seconds=delay)).isoformat() if retry else None}
                temporary = status_file.with_suffix(".tmp")
                temporary.write_text(json.dumps(status, ensure_ascii=False))
                temporary.replace(status_file)
                print(json.dumps({"event": "source_retry_scheduled" if retry else "source_retry_stopped", **status}), flush=True)
                if not retry:
                    raise
                time.sleep(delay)
            else:
                status_file.unlink(missing_ok=True)
                return result
