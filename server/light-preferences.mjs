export const LIGHT_LIMIT = 12;
const STORAGE_KEY = 'piano-light-level';
export function clampLightLevel(value) {
  const level = Number(value);
  return Number.isFinite(level) ? Math.max(1, Math.min(LIGHT_LIMIT, Math.round(level))) : 4;
}
export function readLightLevel(storage) {
  try { return clampLightLevel((storage ?? globalThis.localStorage)?.getItem(STORAGE_KEY) ?? 4); }
  catch { return 4; }
}
export function saveLightLevel(value, storage) {
  const level = clampLightLevel(value);
  try { (storage ?? globalThis.localStorage)?.setItem(STORAGE_KEY, String(level)); } catch {}
  return level;
}
export function scaleLightColor(color, level) {
  const cap = clampLightLevel(level);
  return color.map(channel => Math.round(Math.max(0, Math.min(LIGHT_LIMIT, channel)) * cap / LIGHT_LIMIT));
}
