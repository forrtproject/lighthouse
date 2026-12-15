import { chance, pick, sample, seeded } from './random';
import { VENUES } from './topics';
import { apportion, authorList, newTitle, practices, type WorkRecord } from './works';
import type { AuthorPosition, WorkReplicationStatus } from './types';

const ID = 'a-rehbein';
const [MEMORY_COGNITION, SOCIAL, METHODS, CONSUMER, EDUCATIONAL, PROCEEDINGS, OPEN_PSYCHOLOGY] = VENUES;

/** Letters in `badges`: Preregistered, Registered report, open Data, open Code, open Access. */
type Listed = [year: number, title: string, venue: string, topic: string, position: AuthorPosition, citations: number, badges: string, status?: WorkReplicationStatus];

const LISTED: Listed[] = [
  [2025, 'A close replication of element interactivity effects on problem solving', EDUCATIONAL, 'Cognitive load', 'first', 4, 'PDCA'],
  [2025, 'A meta-analysis of redundant information and learning efficiency', CONSUMER, 'Cognitive load', 'last', 1, 'PRDCA'],
  [2025, 'Interleaving, recognition memory, and individual differences', PROCEEDINGS, 'Memory', 'last', 1, 'PA'],
  [2024, 'Effects of feedback timing on long-term retention', MEMORY_COGNITION, 'Memory', 'middle', 15, 'PA'],
  [2024, 'Retrieval practice, source memory, and individual differences', SOCIAL, 'Memory', 'middle', 12, 'PDCA'],
  [2024, 'Self-explanation shapes exam performance in adults', METHODS, 'Learning', 'first', 10, 'PA'],
  [2023, 'Desirable difficulties, exam performance, and individual differences', SOCIAL, 'Learning', 'first', 24, 'A', 'success'],
  [2023, 'Effects of redundant information on learning efficiency', METHODS, 'Cognitive load', 'first', 19, 'PCA'],
  [2023, 'When worked examples fails: boundary conditions for exam performance', OPEN_PSYCHOLOGY, 'Learning', 'first', 7, 'PA', 'success'],
  [2022, 'Redundant information shapes problem solving in adults', METHODS, 'Cognitive load', 'middle', 10, 'DA'],
  [2022, 'A meta-analysis of split attention and working memory load', METHODS, 'Cognitive load', 'last', 9, 'DCA'],
  [2021, 'Worked examples, skill acquisition, and individual differences', MEMORY_COGNITION, 'Learning', 'last', 34, 'P'],
  [2021, 'Split attention and working memory load: a preregistered study', SOCIAL, 'Cognitive load', 'first', 31, 'DA'],
  [2021, 'When element interactivity fails: boundary conditions for learning efficiency', MEMORY_COGNITION, 'Cognitive load', 'first', 29, 'DA'],
  [2021, 'Does worked examples improve transfer? Evidence from three experiments', EDUCATIONAL, 'Learning', 'middle', 12, 'PA'],
  [2013, 'Retrieval practice and recognition memory: a preregistered study', MEMORY_COGNITION, 'Memory', 'first', 15, 'PA', 'success'],
];

/** Further papers per year, beyond the listed ones and the two sample papers. */
const OTHERS: [year: number, first: number, middle: number, last: number][] = [
  [2008, 2, 0, 0], [2009, 0, 1, 2], [2010, 1, 1, 1], [2011, 2, 0, 1], [2012, 3, 0, 1], [2013, 0, 0, 1], [2014, 1, 2, 1],
  [2015, 2, 0, 0], [2016, 1, 3, 0], [2017, 1, 3, 0], [2018, 0, 2, 1], [2019, 0, 1, 1], [2020, 2, 0, 1],
];
const OTHER_TOPICS = { 'Memory': 14, 'Learning': 14, 'Cognitive load': 10 };
const WELL_CITED = 20, LESS_CITED = 18, OTHER_CITATIONS = 2571 - 805 - 372 - 218 - 15;

/** Papers shared with other authors who have an X-ray, beyond the two sample papers. */
const SHARED: [id: string, from: number, papers: number][] = [['a-marchetti', 2015, 2], ['a-lima', 2011, 4], ['a-lindqvist', 2008, 5], ['a-nakamura', 2008, 10]];

export function rehbeinRecords(contactIds: string[]): WorkRecord[] {
  const rng = seeded('rehbein');
  const used = new Set(LISTED.map(x => x[1]));
  const plan: { position: AuthorPosition; work: WorkRecord['work'] }[] = LISTED.map(([year, title, venue, topic, position, citations, badges, status]) => ({
    position,
    work: {
      doi: '', title, year, venue, topic, citations, replication: { status: status ?? 'untested', count: status ? 1 : 0 },
      openAccess: badges.includes('A'), preregistered: badges.includes('P'), registeredReport: badges.includes('R'),
      openData: badges.includes('D'), openCode: badges.includes('C'), hasProfile: false,
    },
  }));
  plan[0].work.replicates = { targetLabel: 'Haddad et al. 2022', outcome: 'failed' };

  const slots = OTHERS.flatMap(([year, first, middle, last]) =>
    (['first', 'middle', 'last'] as const).flatMap((position, i) => Array.from({ length: [first, middle, last][i] }, () => ({ year, position }))));
  const topics = sample(rng, Object.entries(OTHER_TOPICS).flatMap(([t, n]) => Array.from({ length: n }, () => t)), slots.length);
  const low = Array.from({ length: LESS_CITED }, () => 10 + Math.floor(rng() * 14));
  const high = apportion(OTHER_CITATIONS - low.reduce((s, x) => s + x, 0), Array.from({ length: WELL_CITED }, () => 0.2 + rng() ** 2), 27);
  const citations = sample(rng, [...low, ...high], slots.length);

  const early = slots.filter(s => s.year <= 2012).length;
  const earlyOpen = new Set(sample(rng, [...Array(early).keys()], 4)), earlyData = new Set(sample(rng, [...Array(early).keys()], 3));
  const earlyCode = [...earlyData][0];
  slots.forEach(({ year, position }, i) => {
    const open = i < early
      ? { openAccess: earlyOpen.has(i), preregistered: false, registeredReport: false, openData: earlyData.has(i), openCode: i === earlyCode }
      : { ...practices(rng, year, 0.8), registeredReport: false };
    plan.push({ position, work: {
      doi: '', title: newTitle(rng, topics[i], used), year, venue: pick(rng, VENUES), topic: topics[i], citations: citations[i],
      replication: { status: 'untested', count: 0 }, ...open, hasProfile: false,
    } });
  });
  const report = plan.find(p => p.work.year === 2020)!.work;
  report.preregistered = report.registeredReport = true;

  const partner = new Map<number, string>();
  for (const [id, from, n] of SHARED) {
    const free = plan.map((_, i) => i).filter(i => !partner.has(i) && plan[i].work.year >= from && !plan[i].work.replicates);
    for (const i of sample(rng, free, n)) partner.set(i, id);
  }

  return plan.map(({ position, work }, i) => {
    // Cycling through the contacts first guarantees that each one appears.
    const others = [contactIds[i % contactIds.length]];
    while (others.length < 2 || (others.length < 4 && chance(rng, 0.35))) {
      const id = contactIds[Math.floor(rng() ** 2 * contactIds.length)];
      if (!others.includes(id)) others.push(id);
    }
    if (partner.has(i)) others.splice(chance(rng, 0.5) ? 0 : others.length, 0, partner.get(i)!);
    return { authorIds: authorList(ID, position, others), work: { ...work, doi: `10.5555/lhb.rehbein.${String(i + 1).padStart(3, '0')}` } };
  });
}
