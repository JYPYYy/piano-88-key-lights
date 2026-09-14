"""Deployment-only config gate; not imported by the normal application startup.

No database, filesystem provisioning, authentication attempt or cryptographic signing.
The canonical hash format follows security.admin_password_hash with its default
16-byte token_hex salt: pbkdf2$32-lowercase-hex$64-lowercase-hex. The algorithm is
PBKDF2-HMAC-SHA256, 120000 rounds (implicit, not encoded). Custom salts accepted
by the low-level helper are deliberately outside this deployment profile.
Format validation cannot establish the password, strength, or provenance of a hash.
"""
import sys

FIXED = {
    'BASE_DIR': '/opt/piano-backend/server',
    'DB_PATH': '/var/lib/piano-backend/data/piano.sqlite3',
    'ARTIFACT_DIR': '/srv/piano-backend/artifacts',
    'BIND_HOST': '127.0.0.1',
}
ORIGINS = ('http://127.0.0.1:9310', 'http://localhost:9310')
HEX = frozenset('0123456789abcdef')

# Deployment policy only; config/security defaults and authentication stay unchanged.
# Short-lived device tokens: at most one hour. Human sessions: at most one day,
# with at most an eight-hour idle window and 15-minute recent-auth window.
# Normal Unix timestamps plus these TTLs remain far below SQLite signed int64.
# Rate limiter retains request timestamps per device for 60 seconds; cap its
# per-device list at 120, matching the candidate nginx 120 requests/min ceiling.
NUMERIC_MAX = {
    'TOKEN_TTL_S': 3600,
    'ADMIN_SESSION_ABSOLUTE_S': 86400,
    'ADMIN_SESSION_IDLE_S': 28800,
    'ADMIN_REAUTH_WINDOW_S': 900,
    'DEVICE_RATE_LIMIT_PER_MIN': 120,
}


def canonical_admin_hash(value):
    if not isinstance(value, str):
        return False
    parts = value.split('$')
    return (len(parts) == 3 and parts[0] == 'pbkdf2'
            and len(parts[1]) == 32 and set(parts[1]) <= HEX
            and len(parts[2]) == 64 and set(parts[2]) <= HEX)


def validate(cfg):
    """Return only fixed error codes, never values. cfg is app.config or a fixture."""
    user = cfg.ADMIN_USER
    if (not isinstance(user, str) or not 1 <= len(user) <= 64
            or user != user.strip() or not user.isprintable()):
        return 'E_ADMIN_USER'
    if not canonical_admin_hash(cfg.ADMIN_PASS_HASH):
        return 'E_ADMIN_HASH'
    # config uses pathlib.Path; as_posix also makes synthetic Windows tests
    # compare the Linux deployment paths without changing their components.
    actual = {name: (item.as_posix() if hasattr(item, 'as_posix') else str(item))
              for name in FIXED for item in (getattr(cfg, name),)}
    if actual != FIXED:
        return 'E_RUNTIME_CONFIG'
    if (cfg.BIND_PORT != 9310 or tuple(cfg.ALLOWED_ORIGINS) != ORIGINS
            or cfg.CF_ACCESS_TEAM_DOMAIN or cfg.CF_ACCESS_AUD or cfg.CF_ACCESS_ENABLED):
        return 'E_RUNTIME_CONFIG'
    for name, maximum in NUMERIC_MAX.items():
        value = getattr(cfg, name)
        if type(value) is not int or not 1 <= value <= maximum:
            return 'E_RUNTIME_CONFIG'
    if (cfg.ADMIN_SESSION_IDLE_S > cfg.ADMIN_SESSION_ABSOLUTE_S
            or cfg.ADMIN_REAUTH_WINDOW_S > cfg.ADMIN_SESSION_ABSOLUTE_S):
        return 'E_RUNTIME_CONFIG'
    # No manifest public key requirement: diagnostics must not depend on OTA readiness.
    return None


def main():
    try:
        from . import config
        error = validate(config)
    except Exception:
        # Includes config's int conversion failures. Never expose exception values.
        error = 'E_CONFIG_LOAD'
    if error:
        print('STARTUP_PREFLIGHT ' + error, file=sys.stderr)
        return 2
    print('STARTUP_PREFLIGHT OK_CONFIG_FORMAT; OTA_READINESS_NOT_CHECKED')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
