"""Local SQLite regression for authenticated command acknowledgements."""
import importlib.util
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db, routes_device


class CommandAckTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[2]
        self.folder = TemporaryDirectory(prefix='ack-regression-', dir=root / '.tmp')
        spec = importlib.util.spec_from_file_location('app._ack_test_db', Path(db.__file__))
        self.database = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.database)
        from types import SimpleNamespace
        self.database.config = SimpleNamespace(DB_PATH=Path(self.folder.name) / 'db.sqlite',
                                              ADMIN_SESSION_IDLE_S=3600, LOGIN_FAIL_WINDOW_S=60,
                                              IDEMPOTENCY_TTL_S=3600)
        self.database.init()
        self.clock = patch.object(self.database, 'now', return_value=100)
        self.clock.start()
        self.route_db = patch.object(routes_device, 'db', self.database)
        self.route_db.start()

    def tearDown(self):
        self.route_db.stop()
        self.clock.stop()
        self.database.connect().close()
        self.folder.cleanup()

    def add(self, name='cmd', expires=200, device='test-device'):
        self.database.execute("INSERT INTO commands(command_id,device_id,type,expires_at,created_at,state) VALUES (?,?,'reboot',?,1,'pending')",
                              (name, device, expires))

    def ack(self, name='cmd', status='done', detail=''):
        return routes_device.device_ack(routes_device.AckReq(device_id='test-device', command_id=name,
                                                            status=status, detail=detail), 'test-device')

    def row(self, name='cmd'):
        return dict(self.database.query_one('SELECT * FROM commands WHERE command_id=?', (name,)))

    def test_unknown_and_other_device_are_404(self):
        self.add(device='other-device')
        for name in ('missing', 'cmd'):
            with self.assertRaises(HTTPException) as caught:
                self.ack(name)
            self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(self.row()['state'], 'pending')
        self.assertFalse(self.database.connect().in_transaction)

    def test_repeat_and_conflict_preserve_first_result(self):
        self.add()
        first = self.ack()
        snapshot = self.row()
        self.assertEqual(first, {'ok': True, 'command_id': 'cmd', 'status': 'done'})
        self.assertEqual(self.ack(), first)
        self.assertEqual(self.ack(status='rejected'), first)
        self.assertEqual(self.row(), snapshot)

    def test_expiry_before_at_after_boundary(self):
        for expiry, expected in ((99, 'expired'), (100, 'expired'), (101, 'done')):
            name = str(expiry)
            self.add(name, expiry)
            self.assertEqual(self.ack(name)['status'], expected)

    def test_pruned_result_cannot_be_overwritten(self):
        self.add(expires=100)
        self.database.prune_expired()
        snapshot = self.row()
        self.assertEqual(self.ack()['status'], 'expired')
        self.assertEqual(self.row(), snapshot)

    def test_http_response_compatibility(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        self.add()
        app = FastAPI()
        app.include_router(routes_device.router)
        # Authentication is substituted here; the route and response are real.
        app.dependency_overrides[routes_device.bearer_device] = lambda: 'test-device'
        with TestClient(app) as client:
            payload = {'device_id': 'test-device', 'command_id': 'cmd', 'status': 'done'}
            response = client.post('/api/v1/device/commands/ack', json=payload)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'ok': True, 'command_id': 'cmd', 'status': 'done'})
            payload['command_id'] = 'missing'
            self.assertEqual(client.post('/api/v1/device/commands/ack', json=payload).status_code, 404)
            # Close this isolated DB connection inside the same worker thread.
            @app.get('/test-close')
            def close_connection():
                self.database.connect().close()
                del self.database._local.conn
                return {'closed': True}
            self.assertEqual(client.get('/test-close').status_code, 200)

    def test_transaction_rolls_back_on_sanitization_error(self):
        self.add()
        with patch.object(routes_device, 'public_ack_detail', side_effect=ValueError('test failure')):
            with self.assertRaises(ValueError):
                self.ack()
        self.assertFalse(self.database.connect().in_transaction)
        self.assertEqual(self.row()['state'], 'pending')
        self.assertEqual(self.ack()['status'], 'done')

    def test_concurrent_conflicts_return_one_stable_result(self):
        self.add()
        barrier = threading.Barrier(2)
        def worker(status):
            try:
                barrier.wait(timeout=5)
                return self.ack(status=status)
            finally:
                self.database.connect().close()
                del self.database._local.conn
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(worker, ('done', 'rejected')))
        self.assertEqual(results[0], results[1])
        self.assertEqual(self.row()['ack_status'], results[0]['status'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
