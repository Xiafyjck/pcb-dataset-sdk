"""Durable local catalog of immutable objects, occurrences and source facts."""
import json
from pathlib import Path
import sqlite3

from .relations import digest_id, path_identity, theme_for, volume_id


class Catalog:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        # CPFS readers can hold a rollback-journal read lock longer than SQLite's
        # default five seconds. Keep durable DELETE journaling and wait boundedly.
        self.db = sqlite3.connect(path, timeout=120)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA cache_size=-65536")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS volumes(id TEXT PRIMARY KEY, source_json TEXT NOT NULL,
                status TEXT NOT NULL, marker_json TEXT);
            CREATE TABLE IF NOT EXISTS objects(sha256 TEXT PRIMARY KEY, bytes INTEGER NOT NULL,
                theme TEXT NOT NULL, local_path TEXT, locator_json TEXT);
            CREATE TABLE IF NOT EXISTS occurrences(id TEXT PRIMARY KEY, source_id TEXT NOT NULL,
                path TEXT NOT NULL, sha256 TEXT NOT NULL, entity_kind TEXT, entity_id TEXT,
                case_alias TEXT, inventory_json TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS occurrences_entity ON occurrences(entity_kind,entity_id);
            CREATE INDEX IF NOT EXISTS occurrences_source ON occurrences(source_id);
            CREATE INDEX IF NOT EXISTS occurrences_alias ON occurrences(case_alias,entity_id);
            CREATE INDEX IF NOT EXISTS occurrences_object ON occurrences(sha256);
            CREATE INDEX IF NOT EXISTS objects_hash_bytes ON objects(sha256,bytes);
            CREATE TABLE IF NOT EXISTS facts(id TEXT PRIMARY KEY, source_id TEXT NOT NULL,
                entity_kind TEXT, entity_id TEXT, case_alias TEXT, kind TEXT NOT NULL, fact_json TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS facts_entity ON facts(entity_kind,entity_id);
            CREATE INDEX IF NOT EXISTS facts_source ON facts(source_id);
            CREATE INDEX IF NOT EXISTS facts_alias ON facts(case_alias,entity_id);
            CREATE TABLE IF NOT EXISTS issues(id TEXT PRIMARY KEY, source_id TEXT NOT NULL, issue_json TEXT NOT NULL);
        """)
        self._initialize_statistics()

    def _initialize_statistics(self):
        # Counting the complete indexes on CPFS for every source takes longer
        # than uploading its bytes. Keep exact counters in the same transaction
        # as immutable-row inserts and completion transitions, including writes
        # made by an older publisher after this migration.
        self.db.execute("CREATE TABLE IF NOT EXISTS catalog_statistics(name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
        if self.db.execute("SELECT 1 FROM catalog_statistics WHERE name='schema_version' AND value=1").fetchone():
            return
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            values = self._full_statistics()
            for name, value in values.items():
                self.db.execute("INSERT OR REPLACE INTO catalog_statistics VALUES(?,?)", (name, value))
            for table in ("volumes", "objects", "occurrences", "facts", "issues"):
                extra = ""
                if table == "objects":
                    extra = "UPDATE catalog_statistics SET value=value+NEW.bytes WHERE name='unique_plaintext_bytes';"
                elif table == "occurrences":
                    extra = """UPDATE catalog_statistics SET value=value+(SELECT bytes FROM objects WHERE sha256=NEW.sha256)
                               WHERE name='occurrence_plaintext_bytes';"""
                elif table == "volumes":
                    extra = "UPDATE catalog_statistics SET value=value+(NEW.status='complete') WHERE name='completed_volumes';"
                self.db.execute(f"""CREATE TRIGGER IF NOT EXISTS statistics_insert_{table} AFTER INSERT ON {table}
                    BEGIN UPDATE catalog_statistics SET value=value+1 WHERE name='{table}'; {extra} END""")
            self.db.execute("""CREATE TRIGGER IF NOT EXISTS statistics_volume_status AFTER UPDATE OF status ON volumes
                BEGIN UPDATE catalog_statistics SET value=value+(NEW.status='complete')-(OLD.status='complete')
                    WHERE name='completed_volumes'; END""")
            self.db.execute("INSERT OR REPLACE INTO catalog_statistics VALUES('schema_version',1)")

    def close(self):
        self.db.close()

    def completed(self, row):
        record = self.db.execute("SELECT status FROM volumes WHERE id=?", (volume_id(row),)).fetchone()
        return bool(record and record["status"] == "complete")

    def ingest(self, row, root, inventory, facts, issues):
        source_id = volume_id(row)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO volumes VALUES(?,?,?,NULL)",
                            (source_id, json.dumps(row, ensure_ascii=False), "ingested"))
            for entry in inventory:
                path = entry["source_path"]
                kind, entity_id, alias = path_identity(path)
                existing = self.db.execute("SELECT bytes FROM objects WHERE sha256=?", (entry["sha256"],)).fetchone()
                if existing and existing["bytes"] != entry["bytes"]:
                    raise ValueError("Conflicting byte sizes for the same content hash")
                self.db.execute("INSERT OR IGNORE INTO objects VALUES(?,?,?,?,NULL)",
                                (entry["sha256"], entry["bytes"], theme_for(row, path), str(Path(root) / path)))
                self.db.execute("UPDATE objects SET local_path=? WHERE sha256=? AND locator_json IS NULL",
                                (str(Path(root) / path), entry["sha256"]))
                occurrence = dict(entry, occurrence_id=digest_id(source_id, path), source_id=source_id,
                                  object_id=entry["sha256"], entity_kind=kind, entity_id=entity_id, case_alias=alias)
                self.db.execute("INSERT OR IGNORE INTO occurrences VALUES(?,?,?,?,?,?,?,?)",
                                (occurrence["occurrence_id"], source_id, path, entry["sha256"], kind,
                                 entity_id, alias, json.dumps(occurrence, ensure_ascii=False)))
            for fact in facts:
                self.db.execute("INSERT OR IGNORE INTO facts VALUES(?,?,?,?,?,?,?)",
                                (fact["record_id"], source_id, fact["entity_kind"], fact["entity_id"],
                                 fact["case_alias"], fact["kind"], json.dumps(fact, ensure_ascii=False)))
            for issue in issues:
                self.db.execute("INSERT OR IGNORE INTO issues VALUES(?,?,?)",
                                (digest_id(source_id, issue), source_id, json.dumps(issue, ensure_ascii=False)))

    def pending_objects(self, row):
        return [dict(x) for x in self.db.execute("""
            SELECT DISTINCT o.* FROM objects o JOIN occurrences r ON r.sha256=o.sha256
            WHERE r.source_id=? AND o.locator_json IS NULL ORDER BY o.theme,o.sha256
        """, (volume_id(row),))]

    def locate(self, objects, locator):
        with self.db:
            for obj in objects:
                item = dict(locator, object_id=obj["sha256"], object_bytes=obj["bytes"],
                            member_path="objects/" + obj["sha256"])
                self.db.execute("UPDATE objects SET locator_json=?,local_path=NULL WHERE sha256=?",
                                (json.dumps(item), obj["sha256"]))

    def volume_document(self, row):
        sid = volume_id(row)
        occurrences = [json.loads(x[0]) for x in self.db.execute(
            "SELECT inventory_json FROM occurrences WHERE source_id=? ORDER BY path", (sid,))]
        locators = [json.loads(x[0]) for x in self.db.execute("""
            SELECT DISTINCT o.locator_json FROM objects o JOIN occurrences r ON o.sha256=r.sha256
            WHERE r.source_id=? AND o.locator_json IS NOT NULL
        """, (sid,))]
        return {"schema_version": 1, "source_id": sid, "source": row, "occurrences": occurrences,
                "objects": locators,
                "facts": [json.loads(x[0]) for x in self.db.execute("SELECT fact_json FROM facts WHERE source_id=?", (sid,))],
                "issues": [json.loads(x[0]) for x in self.db.execute("SELECT issue_json FROM issues WHERE source_id=?", (sid,))]}

    def complete(self, row, marker):
        if self.pending_objects(row):
            raise ValueError("Cannot complete a source volume with unpublished objects")
        with self.db:
            self.db.execute("UPDATE volumes SET status='complete',marker_json=? WHERE id=?",
                            (json.dumps(marker), volume_id(row)))

    def statistics(self, audit=False):
        result = {row[0]: row[1] for row in self.db.execute(
            "SELECT name,value FROM catalog_statistics WHERE name!='schema_version'")}
        if audit:
            actual = self._full_statistics()
            if actual != result:
                raise ValueError("Catalog statistics disagree with full independent recount")
        return result

    def _full_statistics(self):
        result = {}
        for table in ("volumes", "objects", "occurrences", "facts", "issues"):
            result[table] = self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        result["completed_volumes"] = self.db.execute("SELECT count(*) FROM volumes WHERE status='complete'").fetchone()[0]
        result["unique_plaintext_bytes"] = self.db.execute("SELECT coalesce(sum(bytes),0) FROM objects").fetchone()[0]
        result["occurrence_plaintext_bytes"] = self.db.execute("""
            SELECT coalesce(sum(o.bytes),0)
            FROM occurrences r INDEXED BY occurrences_object
            JOIN objects o INDEXED BY objects_hash_bytes ON o.sha256=r.sha256
        """).fetchone()[0]
        return result

    def export(self, folder):
        """Export bounded-memory lookup buckets plus auditable source facts."""
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        aliases = {}
        for row in self.db.execute("SELECT case_alias,entity_id FROM facts WHERE kind='case_alias'"):
            aliases.setdefault(row[0], set()).add(row[1])
        resolved = {k: next(iter(v)) for k, v in aliases.items() if len(v) == 1}
        # Aliases are explicit evidence from revisions.json, never UUID prefixes.
        with self.db:
            for alias, entity_id in resolved.items():
                self.db.execute("UPDATE occurrences SET entity_id=? WHERE case_alias=? AND entity_id IS NULL", (entity_id, alias))
                self.db.execute("UPDATE facts SET entity_id=? WHERE case_alias=? AND entity_id IS NULL", (entity_id, alias))
        entities = self.db.execute("""
            SELECT entity_kind,entity_id FROM occurrences WHERE entity_id IS NOT NULL
            UNION SELECT entity_kind,entity_id FROM facts WHERE entity_id IS NOT NULL
        """).fetchall()
        summaries = []
        for kind, entity_id in entities:
            facts = [json.loads(x[0]) for x in self.db.execute(
                "SELECT fact_json FROM facts WHERE entity_kind=? AND entity_id=? ORDER BY id", (kind, entity_id))]
            occurrences = []
            for entry in self.db.execute("SELECT inventory_json FROM occurrences WHERE entity_kind=? AND entity_id=? ORDER BY id", (kind, entity_id)):
                occurrence = json.loads(entry[0]); occurrence["entity_id"] = entity_id
                occurrences.append(occurrence)
            for fact in facts:
                fact["entity_id"] = entity_id
            names = [x["data"]["name"] for x in facts if x["data"].get("name") and x["kind"] in ("project", "article")]
            revisions = sorted({x["data"]["version"] for x in facts if x["kind"] == "revision" and x["data"].get("version")})
            summary = {"kind": kind, "id": entity_id, "names": sorted(set(names)), "revision_count": len(revisions)}
            summaries.append(summary)
            # Hash the entity key for a safe, deterministic path; IDs remain in the body.
            key = digest_id(kind, entity_id)
            target = folder / "entities" / key[:2] / (key + ".json")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(dict(summary, occurrences=occurrences, facts=facts), ensure_ascii=False))
        (folder / "entities.json").write_text(json.dumps(summaries, ensure_ascii=False))
        handles = {}
        try:
            for row in self.db.execute("SELECT sha256,locator_json FROM objects WHERE locator_json IS NOT NULL ORDER BY sha256"):
                prefix = row[0][:2]
                if prefix not in handles:
                    target = folder / "objects" / (prefix + ".jsonl")
                    target.parent.mkdir(exist_ok=True)
                    handles[prefix] = target.open("w")
                handles[prefix].write(row[1] + "\n")
        finally:
            for handle in handles.values():
                handle.close()
        markers = [json.loads(x[0]) for x in self.db.execute("SELECT marker_json FROM volumes WHERE status='complete' ORDER BY id")]
        (folder / "sources.json").write_text(json.dumps(markers, ensure_ascii=False))
        conflicts = {k: sorted(v) for k, v in aliases.items() if len(v) > 1}
        unresolved = {"file_occurrences": self.db.execute(
            "SELECT count(*) FROM occurrences WHERE case_alias IS NOT NULL AND entity_id IS NULL").fetchone()[0],
            "revision_facts": self.db.execute("SELECT count(*) FROM facts WHERE kind='revision' AND entity_id IS NULL").fetchone()[0]}
        available = {row[0] for row in self.db.execute("SELECT sha256 FROM objects WHERE locator_json IS NOT NULL")}
        unavailable = {"revision_designs": 0, "preview_gifs": 0, "resources": 0}
        noncanonical = 0
        for row in self.db.execute("SELECT kind,fact_json FROM facts WHERE kind IN ('revision','frame','resource')"):
            fact = json.loads(row[1]); data = fact["data"]
            field, count = {"revision": ("design_sha256", "revision_designs"),
                            "frame": ("gif_sha256", "preview_gifs"), "resource": ("sha256", "resources")}[row[0]]
            if data.get(field) and data[field] not in available:
                unavailable[count] += 1
            if row[0] == "revision" and data.get("source_context", {}).get("canonical_eligible") is False:
                noncanonical += 1
        (folder / "quality.json").write_text(json.dumps({"statistics": self.statistics(), "ambiguous_case_aliases": conflicts,
            "unresolved_identity_counts": unresolved, "unavailable_reference_observations": unavailable,
            "source_marked_noncanonical_revision_observations": noncanonical}, ensure_ascii=False))
        return len(summaries)
