from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
import candidate_evidence as evidence


def test_source_names_are_not_build_directories(tmp_path, monkeypatch):
    for name in ('scripts/build_binding.py','firmware/build/ignored.c','firmware/build-debug/ignored.c','scripts/normal.py'):
        path=tmp_path/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('# source')
    monkeypatch.setattr(evidence,'ROOT',tmp_path)
    names=dict(evidence.sources())
    assert set(names)=={'scripts/build_binding.py','scripts/normal.py'}
