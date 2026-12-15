import { chance, int, pick, pickWeighted, type Rng } from './random';
import { FIRST_NAMES, LAST_NAMES, TITLE_FORMS, VENUES, VOCABULARY } from './topics';
import type { AuthorPosition, AuthorWork } from './types';

export const LAST_YEAR = 2025;

/** A paper with its ordered author list, so co-authors with an X-ray share one record. */
export interface WorkRecord {
  authorIds: string[];
  work: Omit<AuthorWork, 'position' | 'coauthorIds'>;
}

export const positionOf = (record: WorkRecord, authorId: string): AuthorPosition => {
  const i = record.authorIds.indexOf(authorId);
  return i === 0 ? 'first' : i === record.authorIds.length - 1 ? 'last' : 'middle';
};

export function authorList(me: string, position: AuthorPosition, others: string[]): string[] {
  if (position === 'first') return [me, ...others];
  if (position === 'last') return [...others, me];
  if (others.length < 2) throw new Error(`${me}: a middle author needs two co-authors`);
  return [others[0], me, ...others.slice(1)];
}

/** Picks a title not yet in `used`, so no two papers share one. */
export function newTitle(rng: Rng, topic: string, used: Set<string>): string {
  const { causes, outcomes } = VOCABULARY[topic];
  const all = causes.flatMap(a => outcomes.flatMap(b => TITLE_FORMS.map(form => form(a, b))));
  const title = pick(rng, all.filter(t => !used.has(t)));
  used.add(title);
  return title;
}

export function practices(rng: Rng, year: number, openness: number) {
  const adoption = Math.min(1, Math.max(0, (year - 2008) / 14)) * openness;
  const preregistered = chance(rng, adoption * 0.8);
  return {
    openAccess: chance(rng, 0.2 + adoption * 0.75), preregistered, registeredReport: preregistered && chance(rng, 0.15),
    openData: chance(rng, adoption * 0.85), openCode: chance(rng, adoption * 0.6),
  };
}

export function citationCount(rng: Rng, year: number): number {
  const age = LAST_YEAR - year + 1;
  return Math.round(age * Math.exp(rng() * 2.4 - 0.6) * Math.min(1, age / 4));
}

export function generatedWork(rng: Rng, doi: string, topic: string, year: number, openness: number, used: Set<string>): WorkRecord['work'] {
  return {
    doi, title: newTitle(rng, topic, used), year, venue: pick(rng, VENUES), topic, citations: citationCount(rng, year),
    replication: { status: 'untested', count: 0 }, ...practices(rng, year, openness), hasProfile: false,
  };
}

export function replicationWork(rng: Rng, doi: string, topic: string, year: number): WorkRecord['work'] {
  const { causes, outcomes } = VOCABULARY[topic];
  const kind = pick(rng, ['direct', 'close', 'conceptual']);
  return {
    doi, title: `A ${kind} replication of ${pick(rng, causes)} effects on ${pick(rng, outcomes)}`, year, venue: pick(rng, VENUES), topic,
    citations: citationCount(rng, year), replication: { status: 'untested', count: 0 },
    replicates: {
      targetLabel: `${pick(rng, LAST_NAMES)} et al. ${year - int(rng, 2, 12)}`,
      outcome: pickWeighted(rng, [['success', 4], ['mixed', 2], ['inconclusive', 1], ['failed', 4]] as const, x => x[1])[0],
    },
    openAccess: chance(rng, 0.8), preregistered: true, registeredReport: chance(rng, 0.3),
    openData: chance(rng, 0.85), openCode: chance(rng, 0.6), hasProfile: false,
  };
}

export function newName(rng: Rng, taken: Set<string>): string {
  for (;;) {
    const name = `${pick(rng, FIRST_NAMES)} ${pick(rng, LAST_NAMES)}`;
    if (!taken.has(name)) { taken.add(name); return name; }
  }
}

/** Splits a whole-number total in proportion to the weights, giving every share at least `min`. */
export function apportion(total: number, weights: number[], min = 0): number[] {
  const spare = total - min * weights.length;
  if (spare < 0) throw new Error(`cannot split ${total} into ${weights.length} shares of at least ${min}`);
  const sum = weights.reduce((s, w) => s + w, 0);
  let cumulative = 0, assigned = 0;
  return weights.map(w => {
    cumulative += w;
    const upTo = Math.round((spare * cumulative) / sum), share = upTo - assigned;
    assigned = upTo;
    return min + share;
  });
}
