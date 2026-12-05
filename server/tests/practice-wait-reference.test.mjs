import test from 'node:test';
import assert from 'node:assert/strict';
import {WaitReference} from '../practice-wait-reference.mjs';
import {syntheticWait, syntheticBinding, syntheticLoad, syntheticControl, syntheticLease, syntheticClock} from './synthetic-release.mjs';

function setup(groups = [[60, 64, 67], [60]]) {
  const wait = syntheticWait(groups);
  wait.reconnect(1);
  wait.start({epoch: wait.epoch, releasedSequence: wait.sequence});
  let seq = 0;
  const send = (pitch, velocity = 90, type = 'note_on') => wait.input({epoch: 1, seq: ++seq, deviceTimeUs: seq * 1000, type, pitch, velocity});
  return {wait, send};
}
test('all chord keys must still be held; wrong notes cannot substitute', () => {
  const {wait, send} = setup();
  send(60); send(64); send(66);
  assert.equal(wait.index, 0);
  send(60, 0);
  send(67);
  assert.deepEqual(wait.snapshot().missing, [60]);
  send(60);
  assert.equal(wait.index, 1);
});
test('repeated pitch needs release and fresh attack, not duplicate note-on', () => {
  const {wait, send} = setup([[60], [60]]);
  send(60);
  send(60);
  assert.equal(wait.index, 1);
  send(60, 0);
  send(60);
  assert.equal(wait.snapshot().state, 'finished');
});
test('same pitch in several voices is one physical target', () => {
  const {wait, send} = setup([[60, 60]]);
  send(60);
  assert.equal(wait.snapshot().state, 'finished');
});
test('sustain is not physical held and NoteOn0 releases', () => {
  const {wait} = setup([[60, 64]]);
  wait.input({epoch: 1, seq: 1, deviceTimeUs: 1000, type: 'note_on', pitch: 60, velocity: 90});
  wait.input({epoch: 1, seq: 2, deviceTimeUs: 2000, type: 'cc64', value: 127});
  wait.input({epoch: 1, seq: 3, deviceTimeUs: 3000, type: 'note_on', pitch: 60, velocity: 0});
  wait.input({epoch: 1, seq: 4, deviceTimeUs: 4000, type: 'note_on', pitch: 64, velocity: 90});
  assert.equal(wait.index, 0);
  assert.deepEqual(wait.snapshot().missing, [60]);
});
test('disconnect clears held; reconnect stays paused and rejects stale input', () => {
  const {wait, send} = setup();
  send(60);
  wait.interrupt();
  assert.deepEqual(wait.snapshot().held, []);
  send(64); send(67);
  assert.equal(wait.index, 0);
  wait.reconnect(2);
  assert.equal(wait.state, 'paused');
  assert.throws(() => wait.start(), /baseline/);
  wait.start({epoch: wait.epoch, releasedSequence: wait.sequence});
  send(60);
  assert.deepEqual(wait.snapshot().held, []);
});
test('sequence gaps pause; duplicates cannot advance', () => {
  const {wait} = setup([[60, 64]]);
  const event = {epoch: 1, seq: 1, deviceTimeUs: 1000, type: 'note_on', pitch: 60, velocity: 90};
  wait.input(event);
  wait.input({...event, pitch: 64});
  assert.equal(wait.index, 0);
  wait.input({...event, seq: 3, pitch: 64});
  assert.equal(wait.snapshot().reason, 'input_gap');
  assert.equal(wait.state, 'paused');
  assert.deepEqual(wait.snapshot().held, []);
});
test('held keys from a preceding group cannot satisfy a new group', () => {
  const {wait, send} = setup([[60], [64]]);
  send(64); send(60);
  assert.equal(wait.index, 1);
  send(64);
  assert.equal(wait.index, 1);
  send(64, 0, 'note_off'); send(64);
  assert.equal(wait.state, 'finished');
});
test('old epoch does not alter held state, sequence or target', () => {
  const {wait, send} = setup([[60, 64]]);
  send(60);
  const before = wait.snapshot();
  wait.input({epoch: 0, seq: 999, type: 'note_off', pitch: 60});
  assert.deepEqual(wait.snapshot(), before);
  assert.equal(wait.sequence, 1);
  send(64);
  assert.equal(wait.state, 'finished');
});
test('future epoch pauses and clears held and pedal without accepting the new epoch', () => {
  const {wait} = setup([[60, 64]]);
  wait.input({epoch: 1, seq: 1, deviceTimeUs: 1000, type: 'note_on', pitch: 60, velocity: 90});
  wait.input({epoch: 1, seq: 2, deviceTimeUs: 2000, type: 'cc64', value: 127});
  wait.input({epoch: 2, seq: 1, deviceTimeUs: 1000, type: 'note_on', pitch: 64, velocity: 90});
  assert.equal(wait.state, 'paused');
  assert.equal(wait.snapshot().reason, 'unexpected_epoch');
  assert.equal(wait.epoch, 1);
  assert.equal(wait.index, 0);
  assert.deepEqual(wait.snapshot().held, []);
  assert.equal(wait.pedal, false);
  assert.throws(() => wait.start({epoch: wait.epoch, releasedSequence: wait.sequence}), /baseline/);
  wait.input({epoch: 1, seq: 3, deviceTimeUs: 3000, type: 'note_on', pitch: 64, velocity: 90});
  assert.equal(wait.index, 0);
  wait.reconnect(2);
  assert.equal(wait.state, 'paused');
});
test('invalid epoch interrupts instead of being treated as stale input', () => {
  for (const epoch of [NaN, -1, 1.5, Number.MAX_SAFE_INTEGER + 1]) {
    const {wait, send} = setup();
    send(60);
    wait.input({epoch, seq: 2, deviceTimeUs: 2000, type: 'note_on', pitch: 64, velocity: 90});
    assert.equal(wait.snapshot().reason, 'invalid_epoch');
    assert.deepEqual(wait.snapshot().held, []);
  }
});
test('release baseline must match the current consumed sequence and epoch', () => {
  const wait = syntheticWait([[60]]);
  wait.reconnect(1);
  assert.throws(() => wait.start({releasedBaseline: true}), /baseline/);
  wait.input({epoch: 1, seq: 1, deviceTimeUs: 1000, type: 'note_on', pitch: 60, velocity: 90});
  assert.throws(() => wait.start({epoch: 1, releasedSequence: 1}), /baseline/);
  wait.input({epoch: 1, seq: 2, deviceTimeUs: 2000, type: 'note_off', pitch: 60});
  assert.throws(() => wait.start({epoch: 1, releasedSequence: 1}), /baseline/);
  assert.throws(() => wait.start({epoch: 0, releasedSequence: 2}), /baseline/);
  assert.throws(() => wait.start({epoch: 1, releasedSequence: 3}), /baseline/);
  wait.start({epoch: 1, releasedSequence: 2});
  assert.equal(wait.state, 'waiting');
});
test('pause invalidates old baseline even when the next epoch has the same sequence', () => {
  const wait = syntheticWait([[60]]);
  wait.reconnect(1);
  const old = {epoch: 1, releasedSequence: 0};
  wait.start(old);
  assert.throws(() => wait.start(old), /baseline/);
  wait.pauseUser();
  assert.throws(() => wait.start(old), /baseline/);
  wait.reconnect(2);
  assert.throws(() => wait.start(old), /baseline/);
  wait.start({epoch: 2, releasedSequence: 0});
  assert.equal(wait.state, 'waiting');
  assert.equal(wait.index, 0);
});
test('backward device time interrupts and clears physical state', () => {
  const {wait} = setup();
  wait.input({epoch: 1, seq: 1, deviceTimeUs: 100, type: 'note_on', pitch: 60, velocity: 90});
  wait.input({epoch: 1, seq: 2, deviceTimeUs: 100, type: 'cc64', value: 127});
  wait.input({epoch: 1, seq: 3, deviceTimeUs: 99, type: 'note_on', pitch: 64, velocity: 90});
  assert.equal(wait.snapshot().reason, 'invalid_device_time');
  assert.equal(wait.state, 'paused');
  assert.equal(wait.index, 0);
  assert.deepEqual(wait.snapshot().held, []);
  assert.equal(wait.pedal, false);
  assert.equal(wait.lastDeviceTimeUs, 100);
});
test('old epochs and duplicate packets do not contaminate device time', () => {
  const {wait} = setup([[60, 64]]);
  const first = {epoch: 1, seq: 1, deviceTimeUs: 100, type: 'note_on', pitch: 60, velocity: 90};
  wait.input(first);
  wait.input({...first, epoch: 0, seq: 200, deviceTimeUs: 999999});
  wait.input({...first, deviceTimeUs: 999999});
  assert.equal(wait.lastDeviceTimeUs, 100);
  wait.input({...first, seq: 2, pitch: 64});
  assert.equal(wait.state, 'finished');
  wait.resetLoop(2);
  assert.equal(wait.lastDeviceTimeUs, null);
});
test('missing or invalid device times fail closed', () => {
  for (const deviceTimeUs of [undefined, NaN, -1, 0.5, Infinity, Number.MAX_SAFE_INTEGER + 1]) {
    const {wait} = setup();
    wait.input({epoch: 1, seq: 1, deviceTimeUs, type: 'note_on', pitch: 60, velocity: 90});
    assert.equal(wait.state, 'paused');
    assert.equal(wait.snapshot().reason, 'invalid_device_time');
  }
});
test('user pause preserves connection but invalidates input until a fresh epoch', () => {
  const {wait, send} = setup([[60, 64]]);
  send(60);
  wait.pauseUser();
  assert.equal(wait.connected, true);
  assert.equal(wait.inputReady, false);
  assert.equal(wait.state, 'paused');
  assert.deepEqual(wait.snapshot().held, []);
  const baseline = {epoch: wait.epoch, releasedSequence: wait.sequence};
  assert.throws(() => wait.start(baseline), /baseline/);
  send(64);
  assert.equal(wait.index, 0);
  assert.deepEqual(wait.snapshot().held, []);
  wait.reconnect(2);
  assert.equal(wait.state, 'paused');
  wait.start({epoch: 2, releasedSequence: 0});
  assert.equal(wait.state, 'waiting');
});
test('disconnect while user-paused marks input unavailable; pause cannot restore it', () => {
  const {wait} = setup();
  wait.pauseUser();
  wait.interrupt();
  wait.pauseUser();
  assert.equal(wait.connected, false);
  assert.equal(wait.inputReady, false);
  assert.throws(() => wait.start({epoch: wait.epoch, releasedSequence: wait.sequence}), /baseline/);
});
test('new epoch sequence zero cannot start without device release evidence', () => {
  const wait = new WaitReference([[60]]);
  wait.reconnect(1);
  assert.throws(() => wait.start({epoch: 1, releasedSequence: 0}), /device_release_evidence/);
  assert.equal(wait.state, 'paused');
  wait.input({epoch: 1, seq: 1, deviceTimeUs: 100, type: 'note_off', pitch: 60});
  assert.throws(() => wait.start({epoch: 1, releasedSequence: 1}), /device_release_evidence/);
});
test('device evidence must be complete, current and invalidated after pause', () => {
  let evidence;
  const wait = new WaitReference([[60]], {controlBinding: syntheticControl, leaseEvidence: syntheticLease, deviceClock: syntheticClock,
    loadBinding: syntheticBinding, loadEvidence: syntheticLoad, releaseEvidence: () => evidence});
  wait.reconnect(1);
  const good = {epoch: 1, sequence: 0, generation: wait.baselineGeneration, allReleased: true, complete: true};
  for (const patch of [{epoch: 0}, {sequence: 1}, {generation: -1}, {allReleased: false}, {complete: false}]) {
    evidence = {...good, ...patch};
    assert.throws(() => wait.start({epoch: 1, releasedSequence: 0}), /device_release_evidence/);
  }
  evidence = good;
  wait.start({epoch: 1, releasedSequence: 0});
  wait.pauseUser();
  wait.reconnect(2);
  evidence = {...good, epoch: 2};
  assert.throws(() => wait.start({epoch: 2, releasedSequence: 0}), /device_release_evidence/);
  assert.equal(wait.state, 'paused');
});
test('missing, mismatched and previous load acknowledgements cannot start', () => {
  let loaded = null;
  const wait = new WaitReference([[60]], {controlBinding: syntheticControl, leaseEvidence: syntheticLease, deviceClock: syntheticClock,
    loadBinding: syntheticBinding, loadEvidence: () => loaded,
    releaseEvidence: () => ({epoch: wait.epoch, sequence: wait.sequence,
      generation: wait.baselineGeneration, allReleased: true, complete: true})});
  wait.reconnect(1);
  const start = () => wait.start({epoch: 1, releasedSequence: 0});
  assert.throws(start, /matching_loaded/);
  for (const patch of [{status: 'received'}, {status: 'rejected'}, {revisionId: 'old'},
    {canonicalHash: 'c'.repeat(64)}, {segmentHash: 'd'.repeat(64)}, {loadId: 'previous-load'},
    {aUs: 1}, {bUs: 2000000}]) {
    loaded = {...syntheticLoad(), ...patch};
    assert.throws(start, /matching_loaded/);
    assert.equal(wait.state, 'paused');
  }
  loaded = syntheticLoad();
  start();
  assert.equal(wait.state, 'waiting');
});
test('control lease defaults to deny and binds owner, device, session and epoch', () => {
  let lease = null;
  let now = 100;
  const wait = new WaitReference([[60]], {loadBinding: syntheticBinding, loadEvidence: syntheticLoad,
    controlBinding: syntheticControl, leaseEvidence: () => lease, deviceClock: () => now,
    releaseEvidence: () => ({epoch: wait.epoch, sequence: wait.sequence,
      generation: wait.baselineGeneration, allReleased: true, complete: true})});
  wait.reconnect(1);
  const start = () => wait.start({epoch: 1, releasedSequence: 0});
  assert.throws(start, /valid_control_lease/);
  for (const patch of [{controllerId: 'other'}, {deviceId: 'other'}, {sessionId: 'old'},
    {controlEpoch: 0}, {issuedAtUs: 101}, {expiresAtUs: 100}, {expiresAtUs: 99}]) {
    lease = {...syntheticLease(), ...patch};
    assert.throws(start, /valid_control_lease/);
    assert.equal(wait.state, 'paused');
  }
  lease = syntheticLease();
  now = NaN;
  assert.throws(start, /valid_control_lease/);
  now = lease.expiresAtUs;
  assert.throws(start, /valid_control_lease/);
  lease = {...lease, expiresAtUs: now + 1};
  start();
  assert.equal(wait.state, 'waiting');
});
test('runtime lease expiry clears held and pedal even without new input', () => {
  let now = 100;
  let lease = {...syntheticLease(), expiresAtUs: 200};
  const wait = new WaitReference([[60, 64]], {loadBinding: syntheticBinding, loadEvidence: syntheticLoad,
    controlBinding: syntheticControl, leaseEvidence: () => lease, deviceClock: () => now,
    releaseEvidence: () => ({epoch: wait.epoch, sequence: wait.sequence,
      generation: wait.baselineGeneration, allReleased: true, complete: true})});
  wait.reconnect(1);
  wait.start({epoch: 1, releasedSequence: 0});
  wait.input({epoch: 1, seq: 1, deviceTimeUs: 100, type: 'note_on', pitch: 60, velocity: 90});
  wait.input({epoch: 1, seq: 2, deviceTimeUs: 110, type: 'cc64', value: 127});
  now = 199;
  assert.equal(wait.checkLease().state, 'waiting');
  now = 200;
  assert.equal(wait.checkLease().state, 'paused');
  assert.equal(wait.snapshot().reason, 'control_lease_invalid');
  assert.deepEqual(wait.snapshot().held, []);
  assert.equal(wait.pedal, false);
  assert.equal(wait.connected, true);
  assert.equal(wait.inputReady, false);
  lease = {...lease, expiresAtUs: 400};
  wait.input({epoch: 1, seq: 3, deviceTimeUs: 210, type: 'note_on', pitch: 64, velocity: 90});
  assert.equal(wait.index, 0);
  assert.equal(wait.checkLease().state, 'paused');
});
test('an arriving final chord key cannot advance at the lease deadline', () => {
  let now = 100;
  const wait = syntheticWait([[60, 64]]);
  wait.deviceClock = () => now;
  wait.leaseEvidence = () => ({...syntheticLease(), expiresAtUs: 200});
  wait.reconnect(1);
  wait.start({epoch: 1, releasedSequence: 0});
  wait.input({epoch: 1, seq: 1, deviceTimeUs: 100, type: 'note_on', pitch: 60, velocity: 90});
  now = 200;
  wait.input({epoch: 1, seq: 2, deviceTimeUs: 200, type: 'note_on', pitch: 64, velocity: 90});
  assert.equal(wait.index, 0);
  assert.equal(wait.state, 'paused');
  assert.deepEqual(wait.snapshot().held, []);
});
test('lease clock regression inside the valid interval pauses and survives input reset', () => {
  let now = 100;
  const wait = syntheticWait([[60, 64]]);
  wait.deviceClock = () => now;
  wait.reconnect(1);
  wait.start({epoch: 1, releasedSequence: 0});
  wait.input({epoch: 1, seq: 1, deviceTimeUs: 100, type: 'note_on', pitch: 60, velocity: 90});
  wait.input({epoch: 1, seq: 2, deviceTimeUs: 110, type: 'cc64', value: 127});
  now = 150;
  assert.equal(wait.checkLease().state, 'waiting');
  assert.equal(wait.checkLease().state, 'waiting');
  now = 120;
  assert.equal(wait.checkLease().state, 'paused');
  assert.deepEqual(wait.snapshot().held, []);
  assert.equal(wait.pedal, false);
  assert.equal(wait.index, 0);
  assert.equal(wait.lastLeaseCheckUs, 150);
  wait.reconnect(2);
  assert.throws(() => wait.start({epoch: 2, releasedSequence: 0}), /valid_control_lease/);
  assert.equal(wait.lastLeaseCheckUs, 150);
});
test('finish clears all practice input without disconnecting or losing completion', () => {
  const {wait} = setup([[60, 64]]);
  const generation = wait.baselineGeneration;
  wait.input({epoch: 1, seq: 1, deviceTimeUs: 100, type: 'note_on', pitch: 66, velocity: 90});
  wait.input({epoch: 1, seq: 2, deviceTimeUs: 200, type: 'cc64', value: 127});
  wait.input({epoch: 1, seq: 3, deviceTimeUs: 300, type: 'note_on', pitch: 60, velocity: 90});
  const result = wait.input({epoch: 1, seq: 4, deviceTimeUs: 400, type: 'note_on', pitch: 64, velocity: 90});
  assert.deepEqual(result, {state: 'finished', reason: null, index: 1, epoch: 1,
    missing: [], held: [], pedal: false});
  assert.equal(wait.fresh.size, 0);
  assert.equal(wait.connected, true);
  assert.equal(wait.inputReady, false);
  assert.equal(wait.baselineGeneration, generation + 1);
  assert.equal(wait.sequence, 4);
  assert.equal(wait.lastDeviceTimeUs, 400);
  assert.throws(() => wait.start({epoch: 1, releasedSequence: 4}), /baseline/);
});
test('finished input stays closed for late, duplicate, old and future events and expired lease', () => {
  const {wait, send} = setup([[60]]);
  send(60);
  const before = wait.snapshot();
  const generation = wait.baselineGeneration;
  wait.deviceClock = () => syntheticLease().expiresAtUs;
  for (const event of [
    {epoch: 1, seq: 2, type: 'note_on', pitch: 64, velocity: 90},
    {epoch: 1, seq: 2, type: 'cc64', value: 127},
    {epoch: 1, seq: 2, type: 'note_off', pitch: 60},
    {epoch: 1, seq: 1, type: 'note_on', pitch: 60, velocity: 90},
    {epoch: 0, seq: 999, type: 'cc64', value: 127},
    {epoch: 2, seq: 1, type: 'note_on', pitch: 60, velocity: 90}
  ]) {
    assert.deepEqual(wait.input({...event, deviceTimeUs: 2000}), before);
    assert.deepEqual(wait.checkLease(), before);
    assert.equal(wait.sequence, 1);
    assert.equal(wait.lastDeviceTimeUs, 1000);
    assert.equal(wait.baselineGeneration, generation);
    assert.equal(wait.fresh.size, 0);
    assert.equal(wait.inputReady, false);
  }
});
test('loop after finish needs a new epoch and release evidence; old input cannot replay', () => {
  const {wait, send} = setup([[60]]);
  send(60);
  assert.throws(() => wait.resetLoop(1), /fresh_epoch/);
  wait.resetLoop(2);
  const baseline = {epoch: 2, releasedSequence: 0};
  assert.equal(wait.state, 'paused');
  assert.equal(wait.index, 0);
  const evidence = wait.releaseEvidence;
  wait.releaseEvidence = () => null;
  assert.throws(() => wait.start(baseline), /device_release_evidence/);
  wait.releaseEvidence = evidence;
  wait.start(baseline);
  wait.input({epoch: 1, seq: 2, deviceTimeUs: 2000, type: 'cc64', value: 127});
  send(60);
  assert.equal(wait.index, 0);
  assert.equal(wait.sequence, 0);
  assert.deepEqual(wait.snapshot().held, []);
  assert.equal(wait.pedal, false);
  wait.input({epoch: 2, seq: 1, deviceTimeUs: 3000, type: 'note_on', pitch: 60, velocity: 90});
  assert.equal(wait.state, 'finished');
  assert.equal(wait.index, 1);
  assert.deepEqual(wait.snapshot().held, []);
  assert.equal(wait.inputReady, false);
});
test('initial preparation without a lease can collect physical state but cannot start', () => {
  const wait = syntheticWait([[60]]);
  wait.leaseEvidence = () => null;
  wait.reconnect(1);
  const generation = wait.baselineGeneration;
  wait.input({epoch: 1, seq: 1, deviceTimeUs: 100, type: 'note_on', pitch: 60, velocity: 90});
  wait.input({epoch: 1, seq: 2, deviceTimeUs: 200, type: 'cc64', value: 127});
  wait.checkLease();
  assert.deepEqual(wait.snapshot().held, [60]);
  assert.equal(wait.pedal, true);
  assert.equal(wait.fresh.size, 0);
  assert.equal(wait.index, 0);
  assert.equal(wait.leaseObserved, false);
  assert.equal(wait.inputReady, true);
  assert.equal(wait.baselineGeneration, generation);
  wait.input({epoch: 1, seq: 3, deviceTimeUs: 300, type: 'note_off', pitch: 60});
  wait.input({epoch: 1, seq: 4, deviceTimeUs: 400, type: 'cc64', value: 0});
  assert.throws(() => wait.start({epoch: 1, releasedSequence: 4}), /valid_control_lease/);
  assert.equal(wait.inputReady, true);
  wait.leaseEvidence = syntheticLease;
  wait.start({epoch: 1, releasedSequence: 4});
  assert.equal(wait.state, 'waiting');
});
test('acquired preparation lease expiry or replacement clears once without MIDI traffic', () => {
  for (const invalidation of ['expiry', 'missing', 'owner', 'clock']) {
    let now = 100;
    let lease = {...syntheticLease(), expiresAtUs: 200};
    const wait = syntheticWait([[60]]);
    wait.deviceClock = () => now;
    wait.leaseEvidence = () => lease;
    wait.reconnect(1);
    wait.checkLease();
    assert.equal(wait.leaseObserved, true);
    wait.input({epoch: 1, seq: 1, deviceTimeUs: 100, type: 'note_on', pitch: 60, velocity: 90});
    wait.input({epoch: 1, seq: 2, deviceTimeUs: 110, type: 'cc64', value: 127});
    const generation = wait.baselineGeneration;
    if (invalidation === 'expiry') now = 200;
    if (invalidation === 'missing') lease = null;
    if (invalidation === 'owner') lease = {...lease, controllerId: 'other'};
    if (invalidation === 'clock') now = 99;
    wait.checkLease();
    assert.equal(wait.state, 'paused');
    assert.equal(wait.reason, 'control_lease_invalid');
    assert.equal(wait.connected, true);
    assert.equal(wait.inputReady, false);
    assert.equal(wait.leaseObserved, false);
    assert.deepEqual(wait.snapshot().held, []);
    assert.equal(wait.pedal, false);
    assert.equal(wait.fresh.size, 0);
    assert.equal(wait.index, 0);
    assert.equal(wait.baselineGeneration, generation + 1);
    const stopped = wait.snapshot();
    now = 300;
    lease = {...syntheticLease(), expiresAtUs: 400};
    for (let i = 0; i < 3; i++) {
      assert.deepEqual(wait.checkLease(), stopped);
      assert.deepEqual(wait.input({epoch: 1, seq: 3, deviceTimeUs: 300,
        type: 'note_on', pitch: 60, velocity: 90}), stopped);
      assert.equal(wait.baselineGeneration, generation + 1);
    }
    assert.throws(() => wait.start({epoch: 1, releasedSequence: 2}), /baseline/);
    wait.reconnect(2);
    wait.input({epoch: 1, seq: 3, deviceTimeUs: 300, type: 'cc64', value: 127});
    assert.equal(wait.state, 'paused');
    assert.equal(wait.pedal, false);
    assert.equal(wait.sequence, 0);
    wait.start({epoch: 2, releasedSequence: 0});
    assert.equal(wait.state, 'waiting');
    assert.equal(wait.index, 0);
  }
});
test('start detects an acquired preparation lease expiry without a preceding tick', () => {
  let now = 100;
  const wait = syntheticWait([[60]]);
  wait.deviceClock = () => now;
  wait.leaseEvidence = () => ({...syntheticLease(), expiresAtUs: 200});
  wait.reconnect(1);
  wait.checkLease();
  const generation = wait.baselineGeneration;
  now = 200;
  assert.throws(() => wait.start({epoch: 1, releasedSequence: 0}), /valid_control_lease/);
  assert.equal(wait.reason, 'control_lease_invalid');
  assert.equal(wait.inputReady, false);
  assert.equal(wait.baselineGeneration, generation + 1);
});
test('out-of-keyboard targets are rejected, not silently dropped', () => {
  assert.throws(() => syntheticWait([[109]]), /invalid_group/);
});
