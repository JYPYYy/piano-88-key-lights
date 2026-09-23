import {keyPositions, nominalCentres} from './free-play.mjs';
// All values are LED-centre indices (0..175), not millimetres or MIDI offsets.
export function calibratedCentres({anchors, offsets = {}, width = 4}) {
  if (![3,4].includes(width) || !Array.isArray(anchors) || anchors.length !== 3 ||
      anchors.some(n => !Number.isFinite(n) || n < 0 || n > 175)) throw new Error('invalid_calibration');
  const direction = Math.sign(anchors[2] - anchors[0]);
  if (!direction || direction * (anchors[1]-anchors[0]) <= 0 || direction * (anchors[2]-anchors[1]) <= 0)
    throw new Error('anchors_must_be_monotonic');
  for (const [note, offset] of Object.entries(offsets)) if (!/^\d+$/.test(note) || +note < 21 || +note > 108 || !Number.isFinite(offset))
    throw new Error('invalid_note_offset');
  const keys = keyPositions(), x0=keys[0].centre, xm=keys[39].centre, x1=keys[87].centre;
  const centres=keys.map(k=>{
    const left=k.centre<=xm, a=left?x0:xm, b=left?xm:x1, i=left?0:1;
    return anchors[i]+(k.centre-a)/(b-a)*(anchors[i+1]-anchors[i])+(offsets[k.note]??0);
  });
  if (centres.some((n,i)=>!Number.isFinite(n)||n<0||n>175||(i&&direction*(n-centres[i-1])<=0))) throw new Error('centres_cross_or_outside_strip');
  return centres;
}
// Pure browser preview: null calibration mirrors the firmware's uncalibrated path.
export function nominalLightSpan(centre) {
  let best = null;
  for (const width of [3, 4]) {
    const start = Math.max(0, Math.min(176 - width, Math.round(centre - (width - 1) / 2)));
    const error = Math.abs(start + (width - 1) / 2 - centre);
    if (!best || error < best.error - 0.00001) best = {start, width, error};
  }
  return best;
}

export function allocateLightPixels(calibration, held, highFirst = true) {
  const centres=calibration ? calibratedCentres(calibration) : nominalCentres(highFirst);
  const width=calibration?.width??4;
  const notes=[...new Set(held)].sort((a,b)=>a-b);
  if(notes.some(n=>!Number.isInteger(n)||n<21||n>108))throw new Error('invalid_note');
  const spans = new Map(notes.map(note => {
    const centre = centres[note - 21];
    const span = calibration ? {start:Math.round(centre-(width-1)/2),width} : nominalLightSpan(centre);
    if (!calibration) {
      // Symmetric narrowing preserves the solo quantized centre; no sideways shift.
      const conflicts = () => notes.some(other => other !== note &&
        Array.from({length:span.width}, (_,i) => span.start+i).some(led => {
          const own = Math.abs(led-centre), rival = Math.abs(led-centres[other-21]);
          return rival < own || (rival === own && other < note);
        }));
      while (span.width > 2 && conflicts()) { span.start++; span.width -= 2; }
    }
    return [note, span];
  }));
  const pixels=Array(176).fill(null),counts=Object.fromEntries(notes.map(n=>[n,0]));
  // Every LED has exactly one nearest eligible held-key owner. Ties prefer lower MIDI.
  for(let led=0;led<176;led++) {
    let distance=Infinity;
    for(const note of notes) {
      const centre=centres[note-21];
      const span=spans.get(note);
      if(led<span.start||led>=span.start+span.width)continue;
      const d=Math.abs(led-centre);
      if(d<distance) {pixels[led]=note;distance=d;}
    }
    if(pixels[led]!==null)counts[pixels[led]]++;
  }
  return {pixels,counts,unrepresented:notes.filter(n=>!counts[n])};
}
