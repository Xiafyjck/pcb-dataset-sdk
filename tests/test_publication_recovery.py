import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from pcbdata.publisher import Publisher, SourceDownloadError, retryable_publication


class NotYetReadable(Exception):
    status_code = 404


class PublicationRecoveryTests(unittest.TestCase):
    def test_failed_prefetch_retried_without_reusing_the_failed_future(self):
        with tempfile.TemporaryDirectory() as folder:
            publisher = Publisher.__new__(Publisher)
            publisher.work = Path(folder)
            first = Mock(side_effect=SourceDownloadError('interrupted'))
            replacement = Mock(return_value={'verified_source': True})
            observed = []
            def waiting(delay):
                observed.append(json.loads((publisher.work/'retry-state.json').read_text()))
            with patch.dict('os.environ', {'PCB_SOURCE_RETRY_BASE_SECONDS': '0'}), patch('pcbdata.publisher.time.sleep', side_effect=waiting):
                result = publisher.retry_source_operation({'path': 'source.age'}, 'prepare', replacement, first=first)
            self.assertEqual(result, {'verified_source': True})
            first.assert_called_once()
            replacement.assert_called_once()
            self.assertEqual(observed[0]['phase'], 'waiting')
            self.assertEqual(observed[0]['stage'], 'prepare')
            self.assertFalse((publisher.work/'retry-state.json').exists())

    def test_visibility_recovery_is_bounded_and_never_hides_integrity_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            publisher = Publisher.__new__(Publisher)
            publisher.work = Path(folder)
            operation = Mock(side_effect=NotYetReadable('not ready'))
            with patch.dict('os.environ', {'PCB_SOURCE_OPERATION_ATTEMPTS': '2', 'PCB_SOURCE_RETRY_BASE_SECONDS': '0'}), patch('pcbdata.publisher.time.sleep') as sleep:
                with self.assertRaises(NotYetReadable):
                    publisher.retry_source_operation({'path': 'source.age'}, 'publish', operation)
            self.assertEqual(operation.call_count, 2)
            self.assertEqual(sleep.call_count, 1)
            self.assertEqual(json.loads((publisher.work/'retry-state.json').read_text())['phase'], 'failed')
            corrupt = Mock(side_effect=ValueError('checksum mismatch'))
            with patch('pcbdata.publisher.time.sleep') as sleep:
                with self.assertRaisesRegex(ValueError, 'checksum'):
                    publisher.retry_source_operation({'path': 'source.age'}, 'publish', corrupt)
            corrupt.assert_called_once()
            sleep.assert_not_called()
            self.assertFalse(retryable_publication(ValueError('checksum mismatch')))

