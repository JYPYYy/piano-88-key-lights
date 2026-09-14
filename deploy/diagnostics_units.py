"""Exact project-only service candidates; not connected to Hermes."""
ROOT = '/opt/piano-diagnostics'
PYTHON = '/opt/piano-backend/server/.venv/bin/python'
COMMON = '''UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
CapabilityBoundingSet=
AmbientCapabilities=
RestrictSUIDSGID=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictRealtime=yes
LimitCORE=0
MemoryMax=128M
TasksMax=16
LimitNOFILE=64
CPUQuota=20%
StandardOutput=journal
StandardError=journal
'''
TOOLHOST = '''[Unit]
Description=Piano trusted diagnostics toolhost (not Hermes)
After=piano-readonly.service
Requires=piano-readonly.service
[Service]
Type=simple
User=piano-toolhost
Group=piano-toolhost
RuntimeDirectory=piano-toolhost
RuntimeDirectoryMode=0750
ExecStart=/opt/piano-backend/server/.venv/bin/python -I -B /opt/piano-diagnostics/toolhost_entry.py
Restart=on-failure
RestartSec=5
InaccessiblePaths=/var/lib/piano-backend -/etc/piano-backend -/etc/piano-readonly
RestrictAddressFamilies=AF_UNIX AF_INET
IPAddressDeny=any
IPAddressAllow=localhost
''' + COMMON
SAMPLER = '''[Unit]
Description=Piano bounded twelve-sample diagnostics collection
After=piano-toolhost.service
Requires=piano-toolhost.service
[Service]
Type=oneshot
User=piano-sampler
Group=piano-sampler
SupplementaryGroups=piano-toolhost
StateDirectory=piano-sampler
StateDirectoryMode=0700
ExecStart=/opt/piano-backend/server/.venv/bin/python -I -B /opt/piano-diagnostics/sampler_entry.py
TimeoutStartSec=15min
RuntimeMaxSec=15min
InaccessiblePaths=/var/lib/piano-backend -/etc/piano-backend -/etc/piano-readonly -/etc/piano-toolhost
RestrictAddressFamilies=AF_UNIX
IPAddressDeny=any
''' + COMMON
DROPIN = '''# Only ACL metadata; no DB reads/writes, no existing command replacement.
[Service]
ExecStartPre=+/usr/bin/python3.11 -I -B /opt/piano-diagnostics/diagnostics_acl.py
'''
# -I ignores environment/import injection. Only reviewed root-owned directory added.
ENTRY = '''import sys
sys.path.insert(0, '/opt/piano-diagnostics')
import diagnostics_runtime
try:
    diagnostics_runtime.{function}()
except Exception:
    print('DIAGNOSTICS_FAILED')
    sys.exit(1)
'''
