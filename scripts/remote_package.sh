#!/usr/bin/env bash
# First-flash metadata validation only. No signing key or automatic publication.
# Formal packaging remains blocked until controlled signer/provenance checks exist.
set -euo pipefail
if [ "$#" -ne 1 ]; then
    printf '%s\n' 'Usage: remote_package.sh <explicit NON_RELEASE build-directory>' >&2
    exit 2
fi
python3 "$(dirname "$0")/first_flash_preflight.py" "$1" --release
# Once user-approved signed inputs exist, use offline_package.py explicitly.
# This legacy entry never automatically upgrades a validation build.
# The preflight deliberately exits 2 for release requests. Never merge/copy here.
