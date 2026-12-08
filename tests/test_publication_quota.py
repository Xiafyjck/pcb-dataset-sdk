import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from pcbdata.publisher import Publisher, rate_limit_delay


class CommitQuotaError(Exception):
    status_code = 429
    response_body = {'Code': 10030000001,
                     'Message': 'Commit frequency limit exceeded. Please try again after 46184 seconds.'}


class PublicationQuotaTests(unittest.TestCase):
    def test_server_delay_is_not_confused_with_other_policy_errors(self):
        error = CommitQuotaError()
        self.assertEqual(rate_limit_delay(error), 46184)
        error.retry_after = 47000
        self.assertEqual(rate_limit_delay(error), 47000)
        error.status_code = 400
        self.assertIsNone(rate_limit_delay(error))
        self.assertIsNone(rate_limit_delay(ValueError('checksum mismatch')))

    def test_quota_survives_restart_without_early_requests_or_retry_exhaustion(self):
        with tempfile.TemporaryDirectory() as folder:
            publisher = Publisher.__new__(Publisher)
            publisher.work = Path(folder)
            clock = [1000.0]
            first = Mock(side_effect=CommitQuotaError())
            class SimulatedShutdown(Exception):
                pass
            with patch('pcbdata.publisher.time.time', side_effect=lambda: clock[0]), patch(
                    'pcbdata.publisher.time.sleep', side_effect=SimulatedShutdown):
                with self.assertRaises(SimulatedShutdown):
                    publisher.hub_write('owner/repo', first)
            first.assert_called_once()
            quota = json.loads((publisher.work/'hub-rate-limit.json').read_text())
            self.assertEqual(quota['not_before'], 47189.0)
            restarted = Publisher.__new__(Publisher)
            restarted.work = publisher.work
            times = []
            def commit():
                times.append(clock[0])
                return {'commit_id': 'pinned'}
            def sleep(seconds):
                self.assertLessEqual(seconds, 30)
                self.assertEqual(times, [])
                clock[0] += seconds
            with patch('pcbdata.publisher.time.time', side_effect=lambda: clock[0]), patch(
                    'pcbdata.publisher.time.sleep', side_effect=sleep):
                self.assertEqual(restarted.hub_write('owner/repo', commit), {'commit_id': 'pinned'})
            self.assertEqual(times, [47189.0])
            self.assertFalse((publisher.work/'hub-rate-limit.json').exists())
            self.assertFalse((publisher.work/'retry-state.json').exists())

    def test_sdk_commit_guard_waits_before_sdk_can_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            publisher = Publisher.__new__(Publisher)
            publisher.work = Path(folder)
            clock = [0.0]
            error = CommitQuotaError()
            error.response_body = {'Message': 'Please try again after 70 seconds.'}
            attempts = []
            def commit(**kwargs):
                attempts.append(clock[0])
                if len(attempts) == 1:
                    raise error
                return {'commit_id': 'ok'}
            client = SimpleNamespace(create_commit=commit)
            publisher.api = SimpleNamespace(uploader=SimpleNamespace(_client=client))
            publisher._guard_commit_requests()
            with patch('pcbdata.publisher.time.time', side_effect=lambda: clock[0]), patch(
                    'pcbdata.publisher.time.sleep', side_effect=lambda seconds: clock.__setitem__(0, clock[0]+seconds)):
                self.assertEqual(client.create_commit(repo_id='owner/repo'), {'commit_id': 'ok'})
            self.assertEqual(attempts, [0.0, 75.0])

    def test_metadata_readback_retry_reuses_commit_but_rechecks_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            publisher = Publisher.__new__(Publisher)
            publisher.work = Path(folder)
            path = publisher.work/'manifest.json'
            path.write_text('{}')
            publisher.api = SimpleNamespace(upload_file=Mock(return_value={'commit_id': 'pinned'}))
            publisher.readback_verified = Mock(side_effect=[RuntimeError('not yet readable'), {'verified': True}])
            with self.assertRaises(RuntimeError):
                publisher.upload_verified(path, 'owner/repo', 'runs/r/volumes/v.json')
            self.assertEqual(publisher.upload_verified(path, 'owner/repo', 'runs/r/volumes/v.json'), {'verified': True})
            publisher.api.upload_file.assert_called_once()
            self.assertEqual(publisher.readback_verified.call_count, 2)
            self.assertEqual(publisher.readback_verified.call_args_list[0], publisher.readback_verified.call_args_list[1])

