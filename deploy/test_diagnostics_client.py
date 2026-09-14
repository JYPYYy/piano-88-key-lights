"""Local failure injection; fixed enums only, no production reads."""
import json,subprocess,sys,unittest
from diagnostics_client import CLIENT

class ClientErrors(unittest.TestCase):
    def test_fixed_failure_categories(self):
        cases=[("raise PermissionError(13,'SECRET_SENTINEL')",'PermissionError',13),
               ("raise ValueError('SECRET_SENTINEL')",'ValueError',None),
               ("raise KeyError('SECRET_SENTINEL')",'KeyError',None)]
        for statement,category,errno in cases:
            source=CLIENT.replace('import diagnostics_runtime as d',statement)
            r=subprocess.run([sys.executable,'-I','-B','-c',source],capture_output=True,text=True,timeout=5)
            self.assertEqual(r.returncode,1)
            self.assertNotIn('SECRET_SENTINEL',r.stdout+r.stderr)
            self.assertEqual(r.stderr,'')
            value=json.loads(r.stdout)
            self.assertEqual(value['category'],category)
            self.assertEqual(value.get('errno'),errno)
            self.assertEqual(value['stage'],'import')

if __name__=='__main__':unittest.main()
