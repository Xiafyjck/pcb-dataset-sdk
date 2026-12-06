"""A monitoring reader must not kill a durable publication transaction."""
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest

from pcbdata.catalog import Catalog


class CatalogLockTests(unittest.TestCase):
    def test_writer_survives_reader_longer_than_sqlite_default_timeout(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'catalog.sqlite'
            catalog = Catalog(path)
            digest = 'a' * 64
            with catalog.db:
                catalog.db.execute('INSERT INTO objects VALUES(?,?,?,?,NULL)', (digest, 4, 'history', '/unused'))
            ready, release = threading.Event(), threading.Event()
            def read_snapshot():
                connection = sqlite3.connect(path)
                try:
                    connection.execute('BEGIN')
                    connection.execute('SELECT sha256 FROM objects').fetchall()
                    ready.set()
                    release.wait(15)
                finally:
                    connection.close()
            reader = threading.Thread(target=read_snapshot)
            reader.start()
            timer = None
            try:
                self.assertTrue(ready.wait(5))
                timer = threading.Timer(6, release.set)
                timer.start()
                started = time.monotonic()
                catalog.locate([{'sha256': digest, 'bytes': 4}], {'revision': 'verified'})
                self.assertGreater(time.monotonic() - started, 5)
                row = catalog.db.execute('SELECT local_path,locator_json FROM objects').fetchone()
                self.assertIsNone(row['local_path'])
                self.assertIn('verified', row['locator_json'])
            finally:
                release.set()
                if timer:
                    timer.cancel()
                reader.join(5)
                catalog.close()
