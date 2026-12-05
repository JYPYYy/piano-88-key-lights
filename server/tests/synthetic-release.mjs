import {WaitReference} from '../practice-wait-reference.mjs';

// Unit-test input authority only; does not model B321 state synchronization.
export const syntheticBinding = Object.freeze({revisionId: 'test-revision', canonicalHash: 'a'.repeat(64),
  segmentHash: 'b'.repeat(64), loadId: 'test-load', aUs: 0, bUs: 1000000});
export const syntheticLoad = () => ({...syntheticBinding, status: 'loaded'});
export const syntheticControl = Object.freeze({deviceId: 'test-device', sessionId: 'test-session',
  controllerId: 'test-controller', controlEpoch: 1});
export const syntheticLease = () => ({...syntheticControl, issuedAtUs: 0, expiresAtUs: 1000000});
export const syntheticClock = () => 100;
export function syntheticWait(groups) {
  const wait = new WaitReference(groups, {controlBinding: syntheticControl, leaseEvidence: syntheticLease, deviceClock: syntheticClock,
    loadBinding: syntheticBinding, loadEvidence: syntheticLoad, releaseEvidence: () => ({
    epoch: wait.epoch, sequence: wait.sequence, generation: wait.baselineGeneration,
    allReleased: wait.held.size === 0, complete: true,
  })});
  return wait;
}
