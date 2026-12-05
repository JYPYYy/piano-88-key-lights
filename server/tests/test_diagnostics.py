"""Real routes and SQLite in-memory fixtures, no network, keys, or production DB."""
import json
import sqlite3
import sys
from pathlib import Path
import pytest
from pydantic import ValidationError
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db, routes_admin, routes_device
from app.diagnostics import ACK_DETAILS, public_ack_detail

@pytest.fixture
def isolated(monkeypatch):
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    monkeypatch.setattr(db._local, 'conn', conn, raising=False)
    monkeypatch.setattr(db, 'now', lambda: 2000)
    db.init()
    db.execute("INSERT INTO devices(device_id,board,secret_hash,secret_salt,created_at) VALUES ('test-device','test','fixture','fixture',1000)")
    db.execute("INSERT INTO commands(command_id,device_id,type,expires_at,created_at,state) VALUES ('test-command','test-device','status',3000,1100,'pending')")
    yield
    conn.close()

def test_existing_heartbeat_fields(isolated):
    fields = dict(reset_reason=3, uptime_s=600, idf_version='v5.5.4',chip='ESP32-S3',chip_revision=2,
                  heap_internal_min_ever=1234, heap_psram_free=4567, log_pending=8)
    routes_device.device_heartbeat(routes_device.HeartbeatReq(device_id='test-device', **fields), 'test-device')
    result = routes_admin.overview('fixture')
    assert {k:result['devices'][0][k] for k in fields} == fields
    assert result['server_time']==2000
    assert result['devices'][0]['last_seen']==2000
    assert result['commands'][0]['acked_at'] is None
    assert result['commands'][0]['created_at']==1100

def test_missing_legacy_fields(isolated):
    result = routes_admin.overview('fixture')['devices'][0]
    for key in ('reset_reason','uptime_s','idf_version','chip','chip_revision','heap_internal_min_ever','heap_psram_free','log_pending'):
        assert result[key] is None

@pytest.mark.parametrize('detail', sorted(ACK_DETAILS))
def test_known_ack_reason_and_timestamps(isolated, detail):
    req=routes_device.AckReq(device_id='test-device',command_id='test-command',status='rejected',detail=detail)
    routes_device.device_ack(req, 'test-device')
    row=routes_admin.overview('fixture')['commands'][0]
    assert row['ack_detail']==detail and row['acked_at']==2000 and row['created_at']==1100
    assert row['command_id']=='test-command' and row['ack_status']=='rejected'
    assert 'execution_confirmed' not in row

@pytest.mark.parametrize('detail', ['password=fixture','Bearer fixture','token=fixture','设备当前不接受更新\nsecret=fixture','x'*255,'x'*256,'\x00'])
def test_sensitive_unknown_detail_filtered_at_write_and_read(isolated, detail):
    req=routes_device.AckReq(device_id='test-device',command_id='test-command',status='done',detail=detail)
    routes_device.device_ack(req,'test-device')
    assert db.query_one('SELECT ack_detail FROM commands')['ack_detail']=='[filtered]'
    db.execute('UPDATE commands SET ack_detail=?',(detail,))
    assert routes_admin.overview('fixture')['commands'][0]['ack_detail']=='[filtered]'

def test_detail_length_boundary():
    assert public_ack_detail(None) is None
    assert public_ack_detail('x'*257)=='[filtered]'
    with pytest.raises(ValidationError):
        routes_device.AckReq(device_id='test-device',command_id='test-command',status='done',detail='x'*257)

def test_expired_has_no_fabricated_ack_time(isolated):
    db.execute('UPDATE commands SET expires_at=1500')
    row=routes_admin.overview('fixture')['commands'][0]
    assert row['ack_status']=='expired' and row['acked_at'] is None
