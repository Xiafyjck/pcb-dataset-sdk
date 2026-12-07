from pathlib import Path
from contextlib import closing
import sqlite3
import tempfile
import unittest

from pcbdata.catalog import Catalog


class CatalogStatisticsTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "catalog.sqlite"
        self.catalog = Catalog(self.path)

    def tearDown(self):
        self.catalog.close()
        self.folder.cleanup()

    def insert_source(self, db):
        db.execute("INSERT OR IGNORE INTO volumes VALUES('source','{}','ingested',NULL)")
        db.execute("INSERT OR IGNORE INTO objects VALUES('sha',17,'theme',NULL,NULL)")
        for occurrence in ('one', 'two'):
            db.execute("INSERT OR IGNORE INTO occurrences VALUES(?,'source',?,'sha',NULL,NULL,NULL,'{}')",
                       (occurrence, occurrence))
        db.execute("INSERT OR IGNORE INTO facts VALUES('fact','source',NULL,NULL,NULL,'test','{}')")

    def test_exact_duplicate_counts_transaction_rollback_and_external_writer(self):
        # This connection has no Catalog implementation, as with an older
        # publisher or a recovered SQLite transaction.
        with closing(sqlite3.connect(self.path)) as writer, writer:
            self.insert_source(writer)
            self.insert_source(writer)
            writer.execute("UPDATE volumes SET status='complete'")
            writer.execute("UPDATE volumes SET status='complete'")
        stats = self.catalog.statistics(audit=True)
        self.assertEqual((stats['objects'], stats['occurrences']), (1, 2))
        self.assertEqual((stats['unique_plaintext_bytes'], stats['occurrence_plaintext_bytes']), (17, 34))
        self.assertEqual(stats['completed_volumes'], 1)
        with self.assertRaisesRegex(RuntimeError, 'rollback'):
            with self.catalog.db:
                self.catalog.db.execute("INSERT INTO objects VALUES('aborted',99,'theme',NULL,NULL)")
                raise RuntimeError('rollback')
        self.assertEqual(self.catalog.statistics(audit=True), stats)
        self.catalog.close()
        self.catalog = Catalog(self.path)
        self.assertEqual(self.catalog.statistics(audit=True), stats)

    def test_migrates_existing_rows_once_and_audit_catches_corruption(self):
        with self.catalog.db:
            self.insert_source(self.catalog.db)
        expected = self.catalog.statistics(audit=True)
        self.catalog.close()
        with closing(sqlite3.connect(self.path)) as legacy, legacy:
            names = [x[0] for x in legacy.execute("SELECT name FROM sqlite_schema WHERE type='trigger'")]
            for name in names:
                legacy.execute('DROP TRIGGER ' + name)
            legacy.execute('DROP TABLE catalog_statistics')
        self.catalog = Catalog(self.path)
        self.assertEqual(self.catalog.statistics(audit=True), expected)
        with self.catalog.db:
            self.catalog.db.execute("UPDATE catalog_statistics SET value=value+1 WHERE name='objects'")
        with self.assertRaisesRegex(ValueError, 'independent recount'):
            self.catalog.statistics(audit=True)
