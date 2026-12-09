// Scales the whole UI with wide screens: the layout is sized for 1440 px, so a 2560 px screen at 100% OS scaling
// shows it tiny. Factor = width / 1440, clamped to [1, 1.6], floored to 0.05 steps. Narrow screens keep 1.
export const BASE_WIDTH = 1440
export const MAX_SCALE = 1.6

export function scaleFor(width: number): number {
  if (!Number.isFinite(width) || width <= BASE_WIDTH) return 1
  const f = Math.floor((width / BASE_WIDTH) * 20 + 1e-9) / 20
  return Math.min(MAX_SCALE, Math.max(1, f))
}

export function applyScale(): void {
  const f = scaleFor(window.innerWidth)
  document.documentElement.style.zoom = f === 1 ? '' : String(f)
}

export function initScale(): void {
  applyScale()
  window.addEventListener('resize', applyScale)
}
