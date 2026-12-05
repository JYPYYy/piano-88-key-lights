"""Read-only first-flash input checks. Does not sign, merge, flash or publish."""
import argparse
import hashlib
import json
from pathlib import Path


def inspect(build):
    build=Path(build).resolve()
    metadata=json.loads((build/'flasher_args.json').read_text())
    files=[]
    intervals=[]
    for address,name in metadata['flash_files'].items():
        path=(build/name).resolve()
        if build not in path.parents or not path.is_file():
            raise ValueError('flash input escaped/missing')
        offset=int(address,0)
        size=path.stat().st_size
        if offset+size > 4*1024*1024:
            raise ValueError('flash exceeds 4MB')
        intervals.append((offset,offset+size))
        files.append(dict(address=address,file=name,size=size,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    intervals.sort()
    if any(a[1]>b[0] for a,b in zip(intervals,intervals[1:])):
        raise ValueError('flash inputs overlap')
    return dict(status='VALIDATION_ONLY_NOT_A_RELEASE_PACKAGE',files=files,
                flash_settings=metadata.get('flash_settings',{}),
                blockers=['controlled public key provenance','offline image signature verification',
                          'same-build approved provenance','physical Flash/PSRAM and recovery evidence'])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('build')
    parser.add_argument('--release',action='store_true')
    args=parser.parse_args()
    report=inspect(args.build)
    print(json.dumps(report,indent=2))
    # No override may turn the unsigned/test build into a distributable bundle.
    raise SystemExit(2 if args.release else 0)
