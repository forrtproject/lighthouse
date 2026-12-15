export type Rng = () => number;

/** Seeded generator, so placeholder data is identical on every load. */
export function seeded(seed: string): Rng {
  let h = 2166136261;
  for (const ch of seed) h = Math.imul(h ^ ch.codePointAt(0)!, 16777619);
  return () => {
    h = (h + 0x6d2b79f5) | 0;
    let t = Math.imul(h ^ (h >>> 15), 1 | h);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export const chance = (rng: Rng, p: number) => rng() < p;
export const int = (rng: Rng, min: number, max: number) => min + Math.floor(rng() * (max - min + 1));
export const pick = <T>(rng: Rng, xs: readonly T[]): T => xs[Math.floor(rng() * xs.length)];

export function pickWeighted<T>(rng: Rng, xs: readonly T[], weight: (x: T) => number): T {
  let r = rng() * xs.reduce((s, x) => s + weight(x), 0);
  for (const x of xs) { r -= weight(x); if (r < 0) return x; }
  return xs[xs.length - 1];
}

export function sample<T>(rng: Rng, xs: readonly T[], n: number): T[] {
  const pool = [...xs], out: T[] = [];
  while (out.length < n && pool.length) out.push(pool.splice(Math.floor(rng() * pool.length), 1)[0]);
  return out;
}
