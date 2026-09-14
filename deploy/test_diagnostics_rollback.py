"""No production execution: fail-stop rollback ordering via mocks."""
import contextlib
import io
import unittest
from unittest.mock import patch
import install_diagnostics_authorized as installer

class Rollback(unittest.TestCase):
    def test_observation_does_not_render_secret(self):
        output=io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaises(RuntimeError):installer.observed('fixed_check','fake-secret-never-render',0)
        self.assertNotIn('fake-secret',output.getvalue())
    def test_http_403_is_not_401(self):
        output=io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaises(RuntimeError):installer.observed('manifest_http_status',403,401)
        row=__import__('json').loads(output.getvalue())
        self.assertEqual((row['actual'],row['expected']),(403,401))
    def test_stop_failure_preserves_dependencies(self):
        calls=[]
        def command(argv,timeout=30):
            calls.append(argv)
            raise RuntimeError('STOP_FAILED')
        with patch.object(installer,'started',True),patch.object(installer,'acl_changed',True),patch.object(installer,'run',command),patch.object(installer,'created',[]),contextlib.redirect_stdout(io.StringIO()):
            installer.rollback()
        self.assertTrue(calls)
        self.assertTrue(all(argv[:2]==['systemctl','stop'] for argv in calls))
        self.assertFalse(any('piano-backend' in argv for argv in calls))

if __name__=='__main__':unittest.main()
