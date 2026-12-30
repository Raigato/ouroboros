// The snake that bites its tail. Its body fills from the tail to the head.
const MIDDLE = 50
const RADIUS = 37
const TAIL = 24 // degrees from the top, clockwise
const NECK = 342

const point = (degrees, radius) => {
  const angle = (degrees * Math.PI) / 180
  return `${(MIDDLE + radius * Math.sin(angle)).toFixed(2)} ${(MIDDLE - radius * Math.cos(angle)).toFixed(2)}`
}

/** Half the width of the body at a place from tail (0) to neck (1). */
const half = (at) => (at < 0.45 ? 0.8 + 5.2 * Math.sin((at / 0.45) * (Math.PI / 2)) : at > 0.9 ? 6 - 12 * (at - 0.9) : 6)

function body(until) {
  const outer = []
  const inner = []
  const pieces = Math.max(2, Math.ceil(72 * until))
  for (let piece = 0; piece <= pieces; piece++) {
    const at = (until * piece) / pieces
    const degrees = TAIL + (NECK - TAIL) * at
    outer.push(point(degrees, RADIUS + half(at)))
    inner.unshift(point(degrees, RADIUS - half(at)))
  }
  return `M${[...outer, ...inner].join('L')}Z`
}

/** `fill` is 0 to 1. `awake` opens the eye. */
export function ring(fill, awake) {
  const filled = Math.min(1, Math.max(0, fill))
  const eye = awake ? '<circle class="eye" cx="49" cy="8.6" r="1.9"/>' : '<path class="lid" d="M46.6 8.8q2.4 1.8 4.8 0"/>'
  return `<svg class="ring" viewBox="0 0 100 100" aria-hidden="true">
<path class="track" d="${body(1)}"/>${filled > 0.005 ? `<path class="fill" d="${body(filled)}"/>` : ''}
<path class="head" d="M36.5 10.2C39 4.4 46 2.6 53 4.4C58.5 5.8 63 8 66.2 11L54.5 13.6L63.6 18.8C58 22 50 23.2 44.5 21.6C40.5 20.6 37.6 19.6 37.4 19.4Z"/>${eye}</svg>`
}
