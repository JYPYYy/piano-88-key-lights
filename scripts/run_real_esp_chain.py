"""Load exact uploaded public server manifest module for isolated remote test."""
import importlib.util
from pathlib import Path
import runpy
import sys
import types
root=Path(__file__).resolve().parent
app=types.ModuleType('app');app.__path__=[]
sys.modules['app']=app
spec=importlib.util.spec_from_file_location('app.config',root/'real_chain_config.py')
config=importlib.util.module_from_spec(spec)
sys.modules['app.config']=config
spec.loader.exec_module(config)
app.config=config
spec=importlib.util.spec_from_file_location('app.manifest',root/'real_chain_manifest.py')
module=importlib.util.module_from_spec(spec)
sys.modules['app.manifest']=module
spec.loader.exec_module(module)
app.manifest=module
runpy.run_path(str(root/'test_real_esp_chain.py'),run_name='__main__')
