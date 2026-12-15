import { AUTHORS, INSTITUTIONS, PAPERS } from './placeholder';
import { int, pick, pickWeighted, sample, seeded } from './random';
import { rehbeinRecords } from './rehbein';
import { VENUES } from './topics';
import type { Affiliation, AuthorPosition, AuthorProfile, AuthorWork, Coauthor, IntegrityKind, Paper, WorkReplicationStatus } from './types';
import { LAST_YEAR, authorList, generatedWork, newName, positionOf, replicationWork, type WorkRecord } from './works';

interface Career {
  id: string;
  nameVariants: string[];
  affiliations: Affiliation[];
  /** Year of the first paper. */
  since: number;
  /** All papers, including sample papers, replications and papers shared with other X-ray authors. */
  papers: number;
  topics: [name: string, weight: number][];
  /** Tested papers by result; shared papers count towards it. */
  tested: Record<Exclude<WorkReplicationStatus, 'untested'>, number>;
  /** Generated replications of other people's work, on top of those in the sample papers. */
  replicationsRun: number;
  /** 0–1: how fully the author has adopted open practices by 2025. */
  openness: number;
  notices?: IntegrityKind[];
  /** Co-authors with an X-ray who come later in CAREERS. */
  shared?: [id: string, papers: number][];
}

const job = (institutionId: string, department: string, role: string, from: number, to: number | null = null): Affiliation =>
  ({ institutionId, department, role, from, to });

const REHBEIN = {
  id: 'a-rehbein', nameVariants: ['T. Rehbein'],
  affiliations: [job('i-northbridge', 'School of Psychology', 'Doctoral researcher', 2007, 2013), job('i-halden', 'Department of Cognitive Science', 'Associate Professor', 2013)],
};

/** Order matters: each career is topped up to its total after the ones before it have added shared papers. */
const CAREERS: Career[] = [
  { id: 'a-lima', nameVariants: ['L. F. Lima', 'L. Ferreira Lima'], since: 2010, papers: 34, replicationsRun: 1, openness: 0.8,
    affiliations: [job('i-valealto', 'Instituto de Psicologia', 'Assistant Professor', 2010)],
    topics: [['Social cognition', 5], ['Consumer behaviour', 4], ['Field experiments', 3]], tested: { success: 1, mixed: 1, failed: 2 },
    shared: [['a-okafor', 2], ['a-vos', 2]] },
  { id: 'a-nakamura', nameVariants: ['A. Nakamura-Holt', 'A. Nakamura', '中村 愛子'], since: 2001, papers: 88, replicationsRun: 2, openness: 0.6,
    affiliations: [job('i-northbridge', 'School of Education', 'Postdoctoral researcher', 2001, 2006), job('i-kawanami', 'Graduate School of Education', 'Professor', 2006)],
    topics: [['Learning', 6], ['Education', 3], ['Motivation', 2]], tested: { success: 6, mixed: 1, failed: 2 }, shared: [['a-lindqvist', 5], ['a-brandt', 3]] },
  { id: 'a-lindqvist', nameVariants: ['M. Lindqvist', 'M. K. Lindqvist'], since: 1998, papers: 112, replicationsRun: 2, openness: 0.6,
    affiliations: [job('i-northbridge', 'School of Psychology', 'Professor', 1998)],
    topics: [['Memory', 7], ['Research methods', 3], ['Motivation', 1]], tested: { success: 8, mixed: 2, failed: 2 }, notices: ['correction'],
    shared: [['a-okafor', 4], ['a-vos', 3]] },
  { id: 'a-marchetti', nameVariants: ['S. Marchetti'], since: 2012, papers: 31, replicationsRun: 3, openness: 0.85,
    affiliations: [job('i-valealto', 'Instituto de Psicologia', 'Postdoctoral researcher', 2012, 2016), job('i-mirovia', 'Sociology Unit', 'Senior Researcher', 2016)],
    topics: [['Prosocial behaviour', 5], ['Social cognition', 4], ['Research methods', 2]], tested: { success: 1, mixed: 1, failed: 2 }, shared: [['a-vos', 3]] },
  { id: 'a-okafor', nameVariants: ['D. Okafor', 'D. C. Okafor'], since: 2004, papers: 74, replicationsRun: 3, openness: 0.55,
    affiliations: [job('i-pacifica', 'Department of Psychology', 'Assistant Professor', 2004, 2011), job('i-lakeshore', 'Department of Psychology', 'Professor', 2011)],
    topics: [['Memory', 4], ['Stereotype threat', 4], ['Motivation', 2]], tested: { success: 4, mixed: 2, failed: 3 }, shared: [['a-venkataraman', 6]] },
  { id: 'a-venkataraman', nameVariants: ['M. Venkataraman'], since: 2006, papers: 49, replicationsRun: 1, openness: 0.45,
    affiliations: [job('i-lakeshore', 'Department of Psychology', 'Doctoral researcher', 2006, 2011), job('i-pacifica', 'Department of Psychology', 'Associate Professor', 2011)],
    topics: [['Stereotype threat', 5], ['Self-affirmation', 3], ['Memory', 2]], tested: { success: 1, mixed: 1, failed: 3 }, shared: [['a-brandt', 2]] },
  { id: 'a-vos', nameVariants: ['P. Vos', 'P. J. Vos'], since: 2012, papers: 39, replicationsRun: 4, openness: 0.95,
    affiliations: [job('i-rijnmond', 'Department of Social Psychology', 'Assistant Professor', 2012)],
    topics: [['Research methods', 6], ['Social cognition', 3], ['Memory', 2]], tested: { success: 2, mixed: 1, failed: 0 }, shared: [['a-brandt', 4]] },
  { id: 'a-brandt', nameVariants: ['J. Brandt'], since: 2011, papers: 42, replicationsRun: 3, openness: 0.9,
    affiliations: [job('i-rijnmond', 'Department of Social Psychology', 'Doctoral researcher', 2011, 2015), job('i-halden', 'Department of Psychology', 'Group Leader', 2015)],
    topics: [['Research methods', 4], ['Memory', 4], ['Social cognition', 2]], tested: { success: 2, mixed: 1, failed: 1 } },
];

const REHBEIN_CONTACTS = 17;
const contactNames = new Set(['Mateo Moreau', 'Kaito Varga', 'Hugo Whitlock', 'Oskar Varga']);
const CONTACTS: Coauthor[] = (() => {
  const rng = seeded('contacts');
  while (contactNames.size < 80) newName(rng, contactNames);
  return [...contactNames].map((name, i) => ({ id: `c-${i + 1}`, name, institutionId: pick(rng, INSTITUTIONS).id, hasProfile: false }));
})();

/** Names already in use, so a roster never repeats a co-author's name. */
export const CONTACT_NAMES: ReadonlySet<string> = contactNames;

const paperStatus = (p: Paper): WorkReplicationStatus => {
  if (!p.replications.length) return 'untested';
  const share = p.replications.filter(r => r.outcome === 'success').length / p.replications.length;
  return share >= 2 / 3 ? 'success' : share >= 1 / 3 ? 'mixed' : 'failed';
};

const paperCitations = (p: Paper) => p.citations.reduce((s, y) => s + y.supporting + y.contrasting + y.mentioning, 0);

const SEVERITY: IntegrityKind[] = ['retraction', 'expression_of_concern', 'correction'];

function sampleRecords(): WorkRecord[] {
  return PAPERS.flatMap(p => {
    const practice = (key: string) => p.practices.find(x => x.key === key)?.status === 'yes';
    const paper: WorkRecord = {
      authorIds: p.authors.map(a => a.authorId),
      work: {
        doi: p.doi, title: p.title, year: p.year, venue: p.venue.name, topic: p.topics[0], citations: paperCitations(p),
        replication: { status: paperStatus(p), count: p.replications.length },
        openAccess: practice('open_access'), preregistered: practice('preregistration'), registeredReport: practice('registered_report'),
        openData: practice('open_data'), openCode: practice('open_code'),
        integrity: SEVERITY.find(k => p.integrity.some(e => e.kind === k)), hasProfile: true,
      },
    };
    const replications = p.replications.filter(r => r.authorIds.length).map((r): WorkRecord => ({
      authorIds: r.authorIds,
      work: {
        doi: `10.5555/lhb.rep.${r.id}`, title: `A ${r.kind} replication of “${p.title}”${r.labs > 1 ? ` at ${r.labs} sites` : ''}`, year: r.year, venue: VENUES[6], topic: p.topics[0],
        citations: (LAST_YEAR - r.year + 1) * (4 + r.labs), replication: { status: 'untested', count: 0 },
        // A self-replication does not count as checking others' work.
        replicates: r.authorIds.some(id => paper.authorIds.includes(id)) ? undefined : { targetLabel: p.title, outcome: r.outcome },
        openAccess: r.year >= 2016, preregistered: r.preregistered, registeredReport: r.registeredReport,
        openData: r.preregistered, openCode: r.registeredReport, hasProfile: false,
      },
    }));
    return [paper, ...replications];
  });
}

function careerRecords(c: Career, existing: WorkRecord[]): WorkRecord[] {
  const rng = seeded(`career-${c.id}`);
  const mine = existing.filter(r => r.authorIds.includes(c.id));
  const used = new Set(mine.map(r => r.work.title));
  const circle = sample(rng, CONTACTS.slice(REHBEIN_CONTACTS), Math.min(24, 8 + Math.round(c.papers / 4))).map(x => x.id);
  const span = LAST_YEAR - c.since;
  const doi = (i: number) => `10.5555/lhb.${c.id.slice(2)}.${String(i + 1).padStart(3, '0')}`;

  const withAuthors = (work: WorkRecord['work'], partner?: string): WorkRecord => {
    const senior = (work.year - c.since) / Math.max(span, 12);
    const position = pickWeighted(rng, [['first', 1.1 - senior], ['middle', 0.7], ['last', senior]] as [AuthorPosition, number][], x => x[1])[0];
    const others = new Set<string>(partner ? [partner] : []);
    // Squaring favours the start of the circle, giving a few close collaborators.
    for (const size = int(rng, 2, 4); others.size < size;) others.add(circle[Math.floor(rng() ** 2 * circle.length)]);
    return { authorIds: authorList(c.id, position, [...others]), work };
  };

  const ordinary = c.papers - mine.length - c.replicationsRun;
  const partners = (c.shared ?? []).flatMap(([id, n]) => Array.from({ length: n }, () => CAREERS.find(x => x.id === id)!));
  const records = Array.from({ length: ordinary }, (_, i) => {
    const partner = i > 0 ? partners[i - 1] : undefined;
    const from = Math.max(c.since, partner?.since ?? 0);
    // The square root makes output grow over a career.
    const year = i === 0 ? c.since : from + Math.round(Math.sqrt(rng()) * (LAST_YEAR - from));
    return withAuthors(generatedWork(rng, doi(i), pickWeighted(rng, c.topics, t => t[1])[0], year, c.openness, used), partner?.id);
  });

  // Partners' own totals stay as configured if tested papers and notices fall on unshared work.
  const solo = records.filter(r => r.work.year <= 2020 && !r.authorIds.some(id => id !== c.id && id.startsWith('a-')));
  const candidates = sample(rng, solo, solo.length);
  for (const status of ['success', 'mixed', 'failed'] as const) {
    const already = mine.filter(r => r.work.replication.status === status && !r.work.replicates).length;
    for (let i = already; i < c.tested[status]; i++) {
      const { work } = candidates.pop()!;
      work.replication = { status, count: status === 'mixed' ? int(rng, 2, 4) : int(rng, 1, 3) };
      work.citations = Math.round(work.citations * 1.6) + 12;
    }
  }
  for (const kind of c.notices ?? []) candidates.pop()!.work.integrity = kind;

  for (let i = 0; i < c.replicationsRun; i++) {
    const year = int(rng, Math.max(c.since + 2, 2013), LAST_YEAR);
    records.push(withAuthors(replicationWork(rng, doi(ordinary + i), pickWeighted(rng, c.topics, t => t[1])[0], year)));
  }
  return records;
}

/** Spreads each paper's citations over the years since publication; totals match the papers exactly. */
function citationsByYear(works: AuthorWork[]) {
  const first = Math.min(...works.map(w => w.year));
  const totals = Array.from({ length: LAST_YEAR - first + 1 }, () => 0);
  for (const w of works) {
    const sampled = PAPERS.find(p => p.doi === w.doi);
    if (sampled) {
      for (const y of sampled.citations) totals[y.year - first] += y.supporting + y.contrasting + y.mentioning;
      continue;
    }
    const weights = Array.from({ length: LAST_YEAR - w.year + 1 }, (_, age) => (age + 0.5) * Math.exp(-age / 5));
    const sum = weights.reduce((s, x) => s + x, 0);
    let cumulative = 0, assigned = 0;
    weights.forEach((x, age) => {
      cumulative += x;
      const upTo = Math.round((w.citations * cumulative) / sum);
      totals[w.year - first + age] += upTo - assigned;
      assigned = upTo;
    });
  }
  return totals.map((citations, i) => ({ year: first + i, citations }));
}

function buildProfiles(): Map<string, AuthorProfile> {
  const records = [...sampleRecords(), ...rehbeinRecords(CONTACTS.slice(0, REHBEIN_CONTACTS).map(c => c.id))];
  for (const c of CAREERS) records.push(...careerRecords(c, records));

  const directory = new Map<string, Coauthor>([
    ...CONTACTS.map(c => [c.id, c] as const),
    ...AUTHORS.map(a => [a.id, { id: a.id, name: a.name, institutionId: a.institutionId, hasProfile: true }] as const),
  ]);
  return new Map([REHBEIN, ...CAREERS].map(({ id, nameVariants, affiliations }) => {
    const works = records.filter(r => r.authorIds.includes(id))
      .map((r): AuthorWork => ({ ...r.work, position: positionOf(r, id), coauthorIds: r.authorIds.filter(x => x !== id) }))
      .sort((a, b) => b.year - a.year || b.citations - a.citations);
    const coauthorIds = new Set(works.flatMap(w => w.coauthorIds));
    return [id, {
      author: AUTHORS.find(a => a.id === id)!, nameVariants, affiliations, works,
      coauthors: [...coauthorIds].map(x => directory.get(x)!), citationsByYear: citationsByYear(works),
    }];
  }));
}

export const AUTHOR_PROFILES = buildProfiles();
