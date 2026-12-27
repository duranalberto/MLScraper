/**
 * SVG path of a step line: each value holds until the next point, and the last
 * one until `endX`. Points must be ordered by `x`.
 */
export function stepPath(points: { x: number; y: number }[], endX: number): string {
  if (points.length === 0) return ''
  const [first, ...rest] = points
  const steps = rest.map((point) => ` H${point.x} V${point.y}`).join('')
  return `M${first.x},${first.y}${steps} H${endX}`
}
