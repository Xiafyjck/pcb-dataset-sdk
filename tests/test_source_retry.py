import hashlib
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pcbdata.publisher import fetch_source


class SourceRetryTests(unittest.TestCase):
    def test_download_failure_can_resume_but_pinned_hash_is_still_required(self):
        raw = b'original cipher bytes'
        row = {'dataset': 'example', 'version': 1, 'path': 'source.tar.age',
               'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/'source-cache/example-v1/source.tar.age'
            attempts = []
            def download(*args, **kwargs):
                attempts.append(args)
                if len(attempts) == 1:
                    path.write_bytes(raw[:5])
                    return SimpleNamespace(returncode=1)
                path.write_bytes(raw)
                return SimpleNamespace(returncode=0)
            with patch('pcbdata.publisher.subprocess.run', side_effect=download), patch('pcbdata.publisher.time.sleep'):
                self.assertEqual(fetch_source(row, root), path)
            self.assertEqual(len(attempts), 2)
            path.write_bytes(b'corrupt')
            with patch('pcbdata.publisher.subprocess.run', return_value=SimpleNamespace(returncode=0)) as command:
                with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                    fetch_source(row, root)
                self.assertEqual(command.call_count, 1)
            with patch('pcbdata.publisher.subprocess.run', return_value=SimpleNamespace(returncode=1)) as command, patch('pcbdata.publisher.time.sleep'):
                with self.assertRaisesRegex(RuntimeError, 'after 4 attempts'):
                    fetch_source(row, root)
                self.assertEqual(command.call_count, 4)
