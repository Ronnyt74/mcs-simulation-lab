const DEOXY = [0x7f, 0x1d, 0x1d];
const OXY = [0xef, 0x44, 0x44];
/** SO2 0.55 (or lower) -> #7f1d1d, 1.0 -> #ef4444. */
export function so2Color(so2: number | null | undefined): string {
  // Quadratic so that a mixed-venous 65-80% reads clearly darker than arterial 95-100%.
  const t = Math.max(0, Math.min(1, ((so2 ?? 0.7) - 0.55) / 0.45)) ** 2;
  const c = DEOXY.map((d, i) => Math.round(d + (OXY[i] - d) * t));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}
