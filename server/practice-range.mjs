export function selectPracticeRange(score, a, b) {
  if (!Number.isFinite(a) || !Number.isFinite(b) || a < 0 || a >= b || b > score.duration) {
    throw new Error('invalid_practice_range');
  }
  const selected = score.notes.filter(note => note.start >= a && note.start < b);
  if (!selected.length) throw new Error('empty_practice_range');
  // Sustained notes require an explicit tie policy; do not silently retrigger or truncate.
  if (score.notes.some(note => (note.start < a && note.end > a) ||
      (note.start >= a && note.start < b && note.end > b))) {
    throw new Error('range_crosses_sustained_note');
  }
  const groups = [];
  for (const note of [...selected].sort((x, y) => x.start - y.start)) {
    if (note.pitch < 21 || note.pitch > 108) throw new Error('target_outside_keyboard');
    let group = groups.at(-1);
    if (!group || group.time !== note.start) {
      group = {time: note.start, pitches: []};
      groups.push(group);
    }
    if (!group.pitches.includes(note.pitch)) group.pitches.push(note.pitch);
  }
  return {a, b, groups};
}
