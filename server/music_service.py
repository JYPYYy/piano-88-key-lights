"""Standalone authenticated music service, bound to loopback only."""
import argparse
import os
import sys
from pathlib import Path


def require_runtime(version=None):
    version = sys.version_info if version is None else version
    if version < (3, 11):
        raise RuntimeError('Music service requires Python 3.11 or newer; Python 3.9 device backend environments are not supported.')


require_runtime()

from app.music_authenticated import create_authenticated_app


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--port', type=int, default=19317)
    parser.add_argument('--simulation', action='store_true', help='Enable isolated simulation endpoints, not real device control')
    return parser


def configured_app(args):
    if not 1024 <= args.port <= 65535:
        raise ValueError('music_port_out_of_range')
    root = args.data_dir
    if not root.is_absolute():
        raise ValueError('music_data_dir_must_be_absolute')
    if not root.is_dir():
        raise ValueError('music_data_dir_must_exist')
    return create_authenticated_app(root / 'library.sqlite', root / 'accounts.sqlite',
                                    origin=args.origin, simulation=args.simulation,
                                    quality_bridge_key=os.environ.get('PIANO_QUALITY_BRIDGE_KEY') or None)


def main():
    import uvicorn
    parser = build_parser()
    args = parser.parse_args()
    try:
        app = configured_app(args)
    except ValueError as error:
        parser.error(str(error))
    uvicorn.run(app, host='127.0.0.1', port=args.port, workers=1, proxy_headers=False)


if __name__ == '__main__':
    main()
