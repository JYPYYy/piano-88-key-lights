// Executable contract reference only; not a browser or device input authority.
export class WaitReference {
  constructor(groups, {releaseEvidence = () => null, loadBinding = null, loadEvidence = () => null,
    controlBinding = null, leaseEvidence = () => null, deviceClock = () => NaN} = {}) {
    this.releaseEvidence = releaseEvidence;
    this.loadBinding = loadBinding ? Object.freeze({...loadBinding}) : null;
    this.loadEvidence = loadEvidence;
    this.controlBinding = controlBinding ? Object.freeze({...controlBinding}) : null;
    this.leaseEvidence = leaseEvidence;
    this.deviceClock = deviceClock;
    this.lastLeaseCheckUs = null;
    this.leaseObserved = false;
    if (!Array.isArray(groups) || !groups.length) throw new Error('empty_groups');
    this.groups = groups.map(group => {
      if (!Array.isArray(group) || !group.length || group.some(p => !Number.isInteger(p) || p < 21 || p > 108)) {
        throw new Error('invalid_group');
      }
      return [...new Set(group)];
    });
    this.index = 0;
    this.epoch = -1;
    this.connected = false;
    this.inputReady = false;
    this.baselineGeneration = (this.baselineGeneration ?? 0) + 1;
    this.state = 'paused';
    this.held = new Set();
    this.fresh = new Set();
    this.sequence = 0;
    this.lastDeviceTimeUs = null;
    this.pedal = false;
  }

  reconnect(epoch) {
    if (!Number.isSafeInteger(epoch) || epoch <= this.epoch) throw new Error('fresh_epoch_required');
    this.interrupt('reconnected');
    this.connected = true;
    this.inputReady = true;
    this.epoch = epoch;
    this.sequence = 0;
    this.lastDeviceTimeUs = null;
  }

  resetLoop(epoch) {
    if (this.state !== 'finished') throw new Error('loop_not_finished');
    this.reconnect(epoch);
    this.index = 0;
    this.reason = 'loop_reset';
  }

  pauseUser() {
    if (!this.connected) return;
    this.interrupt('user_pause');
    this.connected = true;
  }

  interrupt(reason = 'disconnected') {
    this.state = 'paused';
    this.reason = reason;
    this.leaseObserved = false;
    this.connected = false;
    this.inputReady = false;
    this.baselineGeneration = (this.baselineGeneration ?? 0) + 1;
    this.held.clear();
    this.fresh.clear();
    this.pedal = false;
  }

  start({epoch, releasedSequence} = {}) {
    if (!this.connected || !this.inputReady || this.state !== 'paused' || this.held.size ||
        epoch !== this.epoch || !Number.isSafeInteger(releasedSequence) ||
        releasedSequence !== this.sequence) throw new Error('released_baseline_required');
    const evidence = this.releaseEvidence();
    if (!evidence || evidence.epoch !== this.epoch || evidence.sequence !== this.sequence ||
        evidence.generation !== this.baselineGeneration || evidence.allReleased !== true ||
        evidence.complete !== true) throw new Error('device_release_evidence_required');
    const binding = this.loadBinding;
    const loaded = this.loadEvidence();
    if (!binding || !loaded || loaded.status !== 'loaded' ||
        !['revisionId', 'canonicalHash', 'segmentHash', 'loadId'].every(key =>
          typeof binding[key] === 'string' && binding[key].length > 0 && loaded[key] === binding[key]) ||
        !Number.isSafeInteger(binding.aUs) || !Number.isSafeInteger(binding.bUs) ||
        binding.aUs < 0 || binding.bUs <= binding.aUs ||
        loaded.aUs !== binding.aUs || loaded.bUs !== binding.bUs) {
      throw new Error('matching_loaded_segment_required');
    }
    this.checkLease();
    if (!this.inputReady || !this.leaseObserved) throw new Error('valid_control_lease_required');
    if (this.index >= this.groups.length) return;
    this.fresh.clear();
    this.state = 'waiting';
    this.reason = null;
  }

  hasValidLease() {
    const control = this.controlBinding;
    const lease = this.leaseEvidence();
    const now = this.deviceClock();
    if (!Number.isSafeInteger(now) || now < 0 ||
        (this.lastLeaseCheckUs !== null && now < this.lastLeaseCheckUs)) return false;
    this.lastLeaseCheckUs = now;
    if (!control || !lease || !['deviceId', 'sessionId', 'controllerId'].every(key =>
      typeof control[key] === 'string' && control[key].length > 0 && lease[key] === control[key]) ||
      !Number.isSafeInteger(control.controlEpoch) || control.controlEpoch < 0 ||
      lease.controlEpoch !== control.controlEpoch || !Number.isSafeInteger(now) || now < 0 ||
      !Number.isSafeInteger(lease.issuedAtUs) || lease.issuedAtUs < 0 || lease.issuedAtUs > now ||
      !Number.isSafeInteger(lease.expiresAtUs) || lease.expiresAtUs <= now) {
      return false;
    }
    return true;
  }

  // Device owner must call this periodically even when no MIDI events arrive.
  checkLease() {
    if (!this.connected || !this.inputReady) return this.snapshot();
    if (this.hasValidLease()) {
      this.leaseObserved = true;
    } else if (this.leaseObserved || this.state === 'waiting') {
      const connected = this.connected;
      this.interrupt('control_lease_invalid');
      this.connected = connected;
    }
    return this.snapshot();
  }

  input(event) {
    this.checkLease();
    if (!this.connected || !this.inputReady) return this.snapshot();
    if (!Number.isSafeInteger(event.epoch) || event.epoch < 0) {
      this.interrupt('invalid_epoch');
      return this.snapshot();
    }
    if (event.epoch < this.epoch) return this.snapshot();
    if (event.epoch > this.epoch) {
      this.interrupt('unexpected_epoch');
      return this.snapshot();
    }
    if (!Number.isSafeInteger(event.seq) || event.seq < 1) {
      this.interrupt('invalid_sequence');
      return this.snapshot();
    }
    if (event.seq <= this.sequence) return this.snapshot();
    if (event.seq !== this.sequence + 1) {
      this.interrupt('input_gap');
      return this.snapshot();
    }
    if (!Number.isSafeInteger(event.deviceTimeUs) || event.deviceTimeUs < 0 ||
        (this.lastDeviceTimeUs !== null && event.deviceTimeUs < this.lastDeviceTimeUs)) {
      this.interrupt('invalid_device_time');
      return this.snapshot();
    }
    this.sequence = event.seq;
    this.lastDeviceTimeUs = event.deviceTimeUs;
    const noteEvent = event.type === 'note_on' || event.type === 'note_off';
    if ((noteEvent && (!Number.isInteger(event.pitch) || event.pitch < 0 || event.pitch > 127)) ||
        (event.type === 'note_on' && (!Number.isInteger(event.velocity) || event.velocity < 0 || event.velocity > 127)) ||
        (event.type === 'cc64' && (!Number.isInteger(event.value) || event.value < 0 || event.value > 127)) ||
        (!noteEvent && event.type !== 'cc64')) {
      this.interrupt('invalid_event');
      return this.snapshot();
    }
    if (event.type === 'cc64') {
      this.pedal = event.value >= 64;
    } else if (event.type === 'note_off' || event.velocity === 0) {
      this.held.delete(event.pitch);
      this.fresh.delete(event.pitch);
    } else if (!this.held.has(event.pitch)) {
      this.held.add(event.pitch);
      if (this.state === 'waiting') this.fresh.add(event.pitch);
    }
    if (this.state === 'waiting' && this.groups[this.index].every(p => this.held.has(p) && this.fresh.has(p))) {
      this.index++;
      this.fresh.clear();
      if (this.index === this.groups.length) {
        this.state = 'finished';
        this.inputReady = false;
        // Clearing practice state is not evidence that physical keys were released.
        this.baselineGeneration++;
        this.held.clear();
        this.pedal = false;
      }
    }
    return this.snapshot();
  }

  snapshot() {
    return {state: this.state, reason: this.reason, index: this.index, epoch: this.epoch,
      missing: (this.groups[this.index] ?? []).filter(p => !this.held.has(p) || !this.fresh.has(p)),
      held: [...this.held], pedal: this.pedal};
  }
}
