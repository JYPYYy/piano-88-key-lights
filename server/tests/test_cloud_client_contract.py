"""Source contract for the device's only outbound HTTPS path.

Every request the piano makes goes through cloud_client_request_reuse: heartbeat,
logs, command acks, the quality lease, firmware manifests and score pages. The
guarantees below are the ones that are easy to lose in an edit and expensive to
lose in the field, so they are pinned here rather than left to review.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SOURCE = Path(__file__).resolve().parents[2] / 'firmware' / 'main' / 'cloud_client.c'


def request_body():
    text = SOURCE.read_text(encoding='utf-8')
    start = text.index('int cloud_client_request_reuse')
    end = text.index('static int cloud_http_do', start)
    return text[start:end]


def test_tls_is_configured_in_exactly_one_place():
    text = SOURCE.read_text(encoding='utf-8')
    body = request_body()
    # Certificate chain and hostname are both verified, redirects are not followed,
    # and no other function in the file may set up its own client.
    assert body.count('cfg.crt_bundle_attach = esp_crt_bundle_attach') == 1
    assert 'cfg.skip_cert_common_name_check = false' in body
    assert 'cfg.disable_auto_redirect = true' in body
    assert text.count('esp_http_client_init(') == 1
    assert 'HTTP_TRANSPORT_OVER_SSL' in body
    for forbidden in ('skip_cert_common_name_check = true',
                      'crt_bundle_attach = NULL',
                      'disable_auto_redirect = false'):
        assert forbidden not in text


def test_a_reused_connection_may_only_serve_the_same_origin():
    body = request_body()
    # Reuse is keyed on scheme://host:port so that different paths on the same
    # server share one handshake. That is only safe with all three checks:
    # the origin must match, the character after it must end the authority
    # (so a.example.com cannot match a.example.com.evil.com), and the client's
    # URL must actually be updated to the new path before the request goes out.
    assert 'cloud_origin_len(normalized_url)' in body
    assert 'strncmp(previous_url, normalized_url, origin) != 0' in body
    assert re.search(r"previous_url\[origin\] != '\\0' && previous_url\[origin\] != '/'", body)
    assert 'esp_http_client_set_url(client, normalized_url)' in body
    # Anything that fails those checks destroys the handle rather than reusing it.
    guarded = body[body.index('client = *connection;'):body.index('reused = (client != NULL);')]
    assert guarded.count('esp_http_client_cleanup(client)') == 1
    assert '*connection = NULL;' in guarded
    assert 'strcmp(previous_url, normalized_url)' not in body, 'whole-URL compare rebuilds per path'


def test_the_origin_helper_stops_at_the_path():
    text = SOURCE.read_text(encoding='utf-8')
    helper = text[text.index('static size_t cloud_origin_len'):]
    helper = helper[:helper.index('\n}') + 2]
    assert "strchr(normalized + strlen(\"https://\"), '/')" in helper
    assert 'strlen(normalized)' in helper, 'a URL with no path is all origin'


def test_a_failed_transfer_never_leaves_a_handle_behind():
    body = request_body()
    # Every early return after the handle exists must null the caller's pointer,
    # otherwise the next call reuses a destroyed client.
    for marker in ('return -2;', 'return -3;', 'return -4;', 'return -5;', 'return -6;'):
        window = body[max(0, body.index(marker) - 400):body.index(marker)]
        assert 'esp_http_client_cleanup(client);' in window, marker
        assert '*connection = NULL;' in window, marker


def test_the_download_yield_still_covers_the_quality_lease():
    body = request_body()
    # Firmware download takes the whole link; the half-second quality sync must
    # stand down rather than tear the image's connection out from under it.
    assert 'strcmp(path, CLOUD_QUALITY_SYNC_PATH) == 0 && ota_update_busy()' in body
    assert body.index('ota_update_busy()') < body.index('esp_http_client_init(')
