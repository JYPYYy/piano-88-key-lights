"""Focused protocol tests, POSIX publication cases skipped on Windows."""
import copy
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'tools/piano_collaboration.py'
if not HELPER.exists():
    HELPER = Path('/srv/piano-collaboration/piano_collaboration.py')
spec = importlib.util.spec_from_file_location('collaboration', HELPER)
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class ProtocolTests(unittest.TestCase):
    def seed(self):
        return dict(protocol_version=1,task_id=c.TASK_ID,revision=1,ack_revision=0,
                    updated_at='2026-09-09T10:19:00+00:00',milestone='WP1',
                    evidence=[],blocker='unknown',next_action='identify existing task',
                    state='unknown',message='synthetic test')

    def test_roundtrip(self):
        self.assertEqual(c.decode(c.encode(self.seed())),self.seed())

    def test_wrong_task(self):
        value=self.seed();value['task_id']='WP2'
        with self.assertRaises(ValueError):c.decode(c.encode(value))

    def test_invalid_revision(self):
        for invalid in (True,0,-1,'1'):
            value=self.seed();value['revision']=invalid
            with self.assertRaises(ValueError):c.decode(c.encode(value))

    @unittest.skipIf(os.name=='nt','POSIX publication tested on ARM')
    def test_publication_and_negative_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            for actor in c.NAMES:(Path(tmp)/actor).mkdir()
            first=self.seed();c.publish(tmp,'executor',first,0)
            old=(Path(tmp)/'executor/000001.md').read_bytes()
            with self.assertRaisesRegex(ValueError,'STALE'):c.publish(tmp,'executor',first,0)
            second=copy.deepcopy(first);second['revision']=2
            with self.assertRaisesRegex(ValueError,'NO_NEW'):c.publish(tmp,'executor',second,1)
            second['message']='new evidence';second['ack_revision']=1
            with self.assertRaisesRegex(ValueError,'ACK_NOT'):c.publish(tmp,'executor',second,1)
            c.publish(tmp,'supervisor',first,0)
            c.publish(tmp,'executor',second,1)
            self.assertEqual(c.latest(tmp,'executor')['revision'],2)
            third=copy.deepcopy(second);third['revision']=3;third['ack_revision']=0
            with self.assertRaisesRegex(ValueError,'ACK_REGRESSION'):c.publish(tmp,'executor',third,2)
            third['ack_revision']=1;third['state']='completed';c.publish(tmp,'executor',third,2)
            fourth=copy.deepcopy(third);fourth['revision']=4;fourth['message']='restart'
            with self.assertRaisesRegex(ValueError,'TASK_TERMINAL'):c.publish(tmp,'executor',fourth,3)
            self.assertEqual((Path(tmp)/'executor/000001.md').read_bytes(),old)
            self.assertEqual(list((Path(tmp)/'executor').glob('.pending-*')),[])

if __name__=='__main__':unittest.main()
