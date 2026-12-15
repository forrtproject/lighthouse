import { authorStats } from '../lib/authorStats';
import { AUTHOR_PROFILES, CONTACT_NAMES } from './authorProfiles';
import { INSTITUTIONS } from './placeholder';
import { chance, int, pick, pickWeighted, sample, seeded, type Rng } from './random';
import type { AuthorProfile, InstitutionProfile, Partner, Researcher, ResearcherYear } from './types';
import { LAST_YEAR, apportion, newName } from './works';

interface Outcomes { success: number; mixed: number; failed: number }
interface OpenRates { oa: number; prereg: number; data: number; code: number }

const OUTCOMES = ['success', 'mixed', 'failed'] as const;
const PRACTICES = ['oa', 'prereg', 'data', 'code'] as const;

type Person = [name: string, firstYear: number, papers: number, topics: string[]];

interface Department {
  name: string;
  researchers: number;
  topics: [name: string, weight: number][];
  /** Department part of the affiliation string, as different papers print it. */
  forms: string[];
  /** Totals for the department; without them it shares in the rest of the institution's totals. */
  papers?: number;
  citations?: number;
  outcomes?: Outcomes;
  replicationsRun?: number;
  people?: Person[];
  /** Topics of each researcher, in order, when there are no named people. */
  topicSets?: string[][];
}

interface Roster {
  id: string;
  type: string;
  city: string;
  /** Institution part of the affiliation string, with a department. */
  names: string[];
  /** Affiliation strings that name no department. */
  bare: string[];
  papers: number;
  citations: number;
  /** Tested papers across the whole roster, including authors with an X-ray. */
  outcomes: Outcomes;
  /** Practice shares for papers from the last five years. */
  open: OpenRates;
  departments: Department[];
}

const openAt = (mean: number): OpenRates => ({ oa: mean * 1.6, prereg: mean * 0.78, data: mean * 0.99, code: mean * 0.63 });

const PSYCHOLOGY: [string, number][] = [['Memory', 5], ['Motivation', 4], ['Social cognition', 4], ['Stereotype threat', 3], ['Research methods', 3]];
const EDUCATION: [string, number][] = [['Motivation', 4], ['Learning', 3], ['Self-affirmation', 3], ['Education', 2]];
const ECONOMICS: [string, number][] = [['Prosocial behaviour', 3], ['Field experiments', 3], ['Behavioural economics', 3], ['Consumer behaviour', 1]];
const BUSINESS: [string, number][] = [['Consumer behaviour', 4], ['Field experiments', 2], ['Behavioural economics', 1]];
const SOCIOLOGY: [string, number][] = [['Prosocial behaviour', 3], ['Social cognition', 3], ['Research methods', 2], ['Field experiments', 1]];
const HEALTH: [string, number][] = [['Health behaviour', 5], ['Motivation', 2]];
const NEUROSCIENCE: [string, number][] = [['Memory', 3], ['Cognitive load', 1]];
const COGNITIVE: [string, number][] = [['Cognitive load', 3], ['Embodied cognition', 3], ['Memory', 2], ['Learning', 1]];

const ROSTERS: Roster[] = [
  { id: 'i-greywater', type: 'College', city: 'Greywater', papers: 778, citations: 15900, outcomes: { success: 19, mixed: 5, failed: 7 }, open: openAt(0.514),
    names: ['Greywater College, Greywater, UK', 'Greywater Coll., Greywater'], bare: ['Greywater College, UK', 'Greywater College', 'Greywater, United Kingdom'],
    departments: [
      { name: 'Education', researchers: 11, topics: EDUCATION, forms: ['School of Education', 'Education Dept.'] },
      { name: 'Psychology', researchers: 7, topics: PSYCHOLOGY, forms: ['Department of Psychology', 'Dept. of Psychology'] },
    ] },
  { id: 'i-halden', type: 'University', city: 'Halden', papers: 1426, citations: 31260, outcomes: { success: 54, mixed: 14, failed: 23 }, open: openAt(0.484),
    names: ['Halden Institute of Technology, Halden, Germany', 'Halden Inst. Technol., Germany'], bare: ['Halden Institute of Technology, Germany', 'Halden Inst. Technol.', 'Halden, Germany'],
    departments: [
      { name: 'Economics', researchers: 18, topics: ECONOMICS, forms: ['Lehrstuhl für Volkswirtschaft', 'Dept. of Economics'] },
      { name: 'Cognitive Science', researchers: 10, topics: COGNITIVE, forms: ['Department of Cognitive Science', 'Fachbereich Kognitionswissenschaft'] },
      { name: 'Psychology', researchers: 8, topics: PSYCHOLOGY, forms: ['Fakultät für Psychologie', 'Department of Psychology'] },
    ] },
  { id: 'i-kawanami', type: 'University', city: 'Kawanami', papers: 1305, citations: 26480, outcomes: { success: 32, mixed: 10, failed: 15 }, open: openAt(0.354),
    names: ['Kawanami University, Kawanami, Japan', 'Kawanami Univ., Japan'], bare: ['Kawanami University, Japan', 'Kawanami Univ.', 'Kawanami, Japan'],
    departments: [
      { name: 'Education', researchers: 13, topics: EDUCATION, forms: ['Graduate School of Education', '教育学研究科'] },
      { name: 'Psychology', researchers: 13, topics: PSYCHOLOGY, forms: ['Department of Psychology', '心理学専攻'] },
    ] },
  { id: 'i-lakeshore', type: 'University', city: 'Lakeshore', papers: 2294, citations: 49870, outcomes: { success: 78, mixed: 36, failed: 58 }, open: openAt(0.404),
    names: ['Lakeshore State University, Lakeshore, USA', 'Lakeshore State Univ., USA'], bare: ['Lakeshore State University, USA', 'Lakeshore State Univ.', 'Lakeshore, USA'],
    departments: [
      { name: 'Psychology', researchers: 21, topics: PSYCHOLOGY, forms: ['Department of Psychology', 'Dept. of Psychology'] },
      { name: 'Education', researchers: 16, topics: EDUCATION, forms: ['College of Education', 'School of Education'] },
      { name: 'Business & Marketing', researchers: 11, topics: BUSINESS, forms: ['School of Business', 'Marketing Group'] },
    ] },
  { id: 'i-mirovia', type: 'Research institute', city: 'Vienna Woods', papers: 879, citations: 17940, outcomes: { success: 21, mixed: 11, failed: 17 }, open: openAt(0.404),
    names: ['Mirovia Institute for Social Research, Vienna Woods, Austria', 'Mirovia Inst., Austria'], bare: ['Mirovia Institute for Social Research, Austria', 'Mirovia Inst.', 'Vienna Woods, Austria'],
    departments: [
      { name: 'Economics', researchers: 9, topics: ECONOMICS, forms: ['Economics Unit', 'Abteilung Volkswirtschaft'] },
      { name: 'Sociology', researchers: 7, topics: SOCIOLOGY, forms: ['Sociology Unit', 'Abteilung Soziologie'] },
    ] },
  { id: 'i-pacifica', type: 'University', city: 'Pacifica', papers: 1878, citations: 41350, outcomes: { success: 56, mixed: 27, failed: 44 }, open: openAt(0.404),
    names: ['Pacifica Coast University, Pacifica, USA', 'Pacifica Coast Univ., USA'], bare: ['Pacifica Coast University, USA', 'Pacifica Coast Univ.', 'Pacifica, USA'],
    departments: [
      { name: 'Psychology', researchers: 21, topics: PSYCHOLOGY, forms: ['Department of Psychology', 'Dept. of Psychology'] },
      { name: 'Health Sciences', researchers: 8, topics: HEALTH, forms: ['School of Public Health', 'Dept. of Health Sciences'] },
      { name: 'Neuroscience', researchers: 5, topics: NEUROSCIENCE, forms: ['Center for Neuroscience', 'Dept. of Neuroscience'] },
    ] },
  { id: 'i-rijnmond', type: 'University', city: 'Rijnmond', papers: 1603, citations: 34120, outcomes: { success: 55, mixed: 18, failed: 29 }, open: openAt(0.594),
    names: ['Rijnmond University, Rijnmond, The Netherlands', 'Rijnmond Univ., Netherlands'], bare: ['Rijnmond University, The Netherlands', 'Rijnmond Univ.', 'Rijnmond, Netherlands'],
    departments: [
      { name: 'Sociology', researchers: 15, topics: SOCIOLOGY, forms: ['Afdeling Sociologie', 'Department of Sociology'] },
      { name: 'Psychology', researchers: 12, topics: PSYCHOLOGY, forms: ['Department of Social Psychology', 'Afdeling Sociale Psychologie'] },
      { name: 'Education', researchers: 3, topics: EDUCATION, forms: ['Faculteit Onderwijswetenschappen', 'Department of Education'] },
    ] },
  { id: 'i-valealto', type: 'University', city: 'Vale Alto', papers: 1332, citations: 25610, outcomes: { success: 25, mixed: 12, failed: 16 }, open: { oa: 0.86, prereg: 0.42, data: 0.53, code: 0.34 },
    names: ['Universidade de Vale Alto, Vale Alto, Brazil', 'Univ. Vale Alto, Brazil'], bare: ['Universidade de Vale Alto, Brazil', 'Univ. Vale Alto', 'Vale Alto, Brazil'],
    departments: [
      { name: 'Psychology', researchers: 16, topics: PSYCHOLOGY, forms: ['Instituto de Psicologia', 'Dept. of Psychology'],
        papers: 848, citations: 16378, outcomes: { success: 17, mixed: 8, failed: 9 }, replicationsRun: 10,
        people: [
          ['Farid Gallant', 2015, 36, ['Stereotype threat', 'Research methods', 'Memory']],
          ['Greta Quint', 2004, 47, ['Research methods', 'Memory']],
          ['Ines Dvorak', 2017, 19, ['Social cognition', 'Memory']],
          ['Kaito Ulrich', 2012, 29, ['Motivation', 'Research methods']],
          ['Lena Lindahl', 1997, 129, ['Stereotype threat', 'Research methods', 'Memory']],
          ['Mateo Whitlock', 2013, 19, ['Social cognition', 'Stereotype threat']],
          ['Nadia Ulrich', 2010, 58, ['Motivation', 'Stereotype threat']],
          ['Samir Rautio', 1999, 108, ['Stereotype threat', 'Motivation', 'Memory']],
          ['Tilda Ilves', 2021, 5, ['Stereotype threat', 'Research methods']],
          ['Tilda Petrakis', 2004, 74, ['Motivation', 'Memory']],
          ['Umar Ostrowski', 1996, 121, ['Stereotype threat']],
          ['Vera Rautio', 2018, 25, ['Research methods']],
          ['Vera Teixeira', 2009, 39, ['Motivation', 'Research methods']],
          ['Yara Castellan', 1996, 89, ['Memory']],
          ['Yara Nwosu', 2013, 16, ['Motivation', 'Memory']],
        ] },
      { name: 'Education', researchers: 7, topics: EDUCATION, forms: ['Faculdade de Educação', 'Fac. Educação'], outcomes: { success: 5, mixed: 3, failed: 5 },
        topicSets: [['Learning', 'Motivation'], ['Learning', 'Self-affirmation'], ['Motivation', 'Education'], ['Learning', 'Education'], ['Learning'], ['Motivation'], ['Self-affirmation']] },
      { name: 'Economics', researchers: 5, topics: ECONOMICS, forms: ['Departamento de Economia', 'Dept. of Economics'], outcomes: { success: 3, mixed: 1, failed: 2 },
        topicSets: [['Field experiments', 'Consumer behaviour'], ['Field experiments', 'Prosocial behaviour'], ['Field experiments'], ['Consumer behaviour', 'Behavioural economics'], ['Prosocial behaviour']] },
    ] },
  { id: 'i-northbridge', type: 'University', city: 'Northbridge', papers: 2279, citations: 47722, outcomes: { success: 93, mixed: 21, failed: 34 }, open: openAt(0.514),
    names: ['University of Northbridge, Northbridge, UK', 'Univ. Northbridge, UK'], bare: ['University of Northbridge, UK', 'Univ. Northbridge', 'Northbridge, United Kingdom'],
    departments: [
      { name: 'Psychology', researchers: 23, topics: PSYCHOLOGY, forms: ['School of Psychology', 'Dept. of Psychology'] },
      { name: 'Education', researchers: 8, topics: EDUCATION, forms: ['School of Education', 'Faculty of Education'] },
      { name: 'Economics', researchers: 6, topics: ECONOMICS, forms: ['Department of Economics', 'Sch. of Economics'] },
      { name: 'Neuroscience', researchers: 5, topics: NEUROSCIENCE, forms: ['Centre for Neuroscience', 'Dept. of Neuroscience'] },
    ] },
];

/** Co-authored papers between institutions; each pair appears on both pages. */
const LINKS: [string, string, number][] = [
  ['i-valealto', 'i-lakeshore', 132], ['i-valealto', 'i-rijnmond', 89], ['i-northbridge', 'i-halden', 148], ['i-northbridge', 'i-greywater', 96],
  ['i-northbridge', 'i-rijnmond', 103], ['i-halden', 'i-kawanami', 121], ['i-halden', 'i-mirovia', 64], ['i-mirovia', 'i-rijnmond', 77],
  ['i-pacifica', 'i-lakeshore', 174], ['i-pacifica', 'i-kawanami', 83],
];
const EXTERNAL: [string, Partner][] = [
  ['i-valealto', { name: 'Universidad del Río Claro', country: 'AR', papers: 165 }], ['i-halden', { name: 'Nordhavn Polytechnic', country: 'NO', papers: 92 }],
  ['i-mirovia', { name: 'Tarnbrück Social Data Archive', country: 'CH', papers: 58 }], ['i-rijnmond', { name: 'Scheldewijk University', country: 'BE', papers: 126 }],
  ['i-kawanami', { name: 'Hanseong Sample University', country: 'KR', papers: 109 }], ['i-pacifica', { name: 'Larkmoor University', country: 'CA', papers: 137 }],
  ['i-lakeshore', { name: 'Prairie Forks University', country: 'CA', papers: 141 }], ['i-greywater', { name: 'Glenfallow University', country: 'IE', papers: 47 }],
  ['i-northbridge', { name: 'Glenfallow University', country: 'IE', papers: 88 }],
];

/** Per field: how often its papers are tested, and how often they then hold up, relative to the others. */
const FIELD_PATTERN: Record<string, [tested: number, heldUp: number]> = {
  'Cognitive load': [0.86, 0.62], 'Memory': [1.3, 1.17], 'Self-affirmation': [1.34, 1.27], 'Motivation': [1, 0.98],
  'Learning': [1.05, 1.01], 'Field experiments': [0.6, 1], 'Stereotype threat': [0.79, 1.21], 'Research methods': [0.82, 0.93],
  'Health behaviour': [1.19, 0.61], 'Embodied cognition': [1.13, 0.55], 'Education': [0.75, 1.23], 'Behavioural economics': [1, 1.43],
  'Consumer behaviour': [1.06, 0.82],
};
const average = (r: Researcher, i: 0 | 1) => r.topics.reduce((s, t) => s + (FIELD_PATTERN[t]?.[i] ?? 1), 0) / r.topics.length;

const sumOf = <T>(xs: T[], f: (x: T) => number) => xs.reduce((s, x) => s + f(x), 0);

function yearCounts(rng: Rng, firstYear: number, papers: number): Map<number, number> {
  const counts = new Map<number, number>([[firstYear, 1]]);
  for (let i = 1; i < papers; i++) {
    const y = firstYear + Math.round(Math.sqrt(rng()) * (LAST_YEAR - firstYear));
    counts.set(y, (counts.get(y) ?? 0) + 1);
  }
  return new Map([...counts].sort((a, b) => a[0] - b[0]));
}

/** Roster entry for an author with an X-ray, with the same figures as their own page. */
function fromProfile(p: AuthorProfile): Researcher {
  const s = authorStats(p);
  return {
    id: p.author.id, name: p.author.name, profileId: p.author.id, rawAffiliations: [],
    topics: s.topics.slice(0, 3).map(t => t.name), firstYear: s.firstYear, papers: s.works.length, citations: s.citations,
    tested: s.tested.length, outcomes: { ...s.outcomes }, replicationsRun: s.replicationsRun.length, notices: s.notices.length,
    years: s.years.map(year => {
      const ws = p.works.filter(w => w.year === year);
      return { year, papers: ws.length, oa: ws.filter(w => w.openAccess).length, prereg: ws.filter(w => w.preregistered).length,
        data: ws.filter(w => w.openData).length, code: ws.filter(w => w.openCode).length };
    }).filter(y => y.papers),
  };
}

type Placed = { dept: Department; r: Researcher };

function addAffiliations(rng: Rng, roster: Roster, staff: Placed[]) {
  const total = Math.round(staff.length * 69 / 28), bare = Math.round(total * 0.17);
  const placed = staff.map(() => 1);
  for (let i = staff.length; i < total - bare; i++) placed[i % staff.length]++;
  const spellings = new Map(roster.departments.map(d => [d, d.forms.flatMap(form => roster.names.map(name => `${form}, ${name}`))]));
  const printed = new Map<Department, number>();
  staff.forEach(({ dept, r }, i) => {
    const all = spellings.get(dept)!, from = printed.get(dept) ?? 0;
    r.rawAffiliations = Array.from({ length: placed[i] }, (_, k) => all[(from + k) % all.length]);
    printed.set(dept, from + placed[i]);
  });
  sample(rng, staff, bare).forEach(({ r }, i) => r.rawAffiliations.push(roster.bare[i % roster.bare.length]));
}

/** Spreads open practices over generated papers; rounding carries over, so recent shares match the roster's rates. */
function addPractices(roster: Roster, staff: Researcher[]) {
  const carry: Record<string, number> = {};
  const recent = (y: ResearcherYear) => y.year > LAST_YEAR - 5;
  for (const key of PRACTICES) {
    const known = staff.filter(r => r.profileId).flatMap(r => r.years).filter(recent);
    carry[key] = sumOf(known, y => y.papers * roster.open[key] - y[key]);
  }
  for (const y of staff.filter(r => !r.profileId).flatMap(r => r.years)) {
    for (const key of PRACTICES) {
      const id = recent(y) ? key : `${key}-early`;
      const ramp = recent(y) ? 1 : Math.max(key === 'oa' ? 0.2 : 0.03, (y.year - 2007) / 15);
      const due = (carry[id] ?? 0.5) + y.papers * roster.open[key] * ramp;
      y[key] = Math.min(y.papers, Math.max(0, Math.floor(due)));
      carry[id] = due - y[key];
    }
  }
}

function buildStaff(rng: Rng, roster: Roster, taken: Set<string>): Placed[] {
  const profiled = [...AUTHOR_PROFILES.values()].filter(p => p.author.institutionId === roster.id);
  const staff: Placed[] = [];
  for (const dept of roster.departments) {
    const unit = profiled.filter(p => dept.forms.includes(p.author.department)).map(fromProfile);
    staff.push(...unit.map(r => ({ dept, r })));
    for (let i = 0; i < dept.researchers - unit.length; i++) {
      const person = dept.people?.[i];
      const topics = new Set(person?.[3] ?? dept.topicSets?.[i]);
      for (const size = topics.size || pickWeighted(rng, [1, 2, 3], n => [3, 5, 2][n - 1]); topics.size < Math.min(size, dept.topics.length);) {
        topics.add(pickWeighted(rng, dept.topics, t => t[1])[0]);
      }
      staff.push({ dept, r: {
        id: `${roster.id}-${staff.length + 1}`, name: person?.[0] ?? newName(rng, taken), rawAffiliations: [], topics: [...topics],
        firstYear: person?.[1] ?? int(rng, 1996, 2021), papers: person?.[2] ?? 0, citations: 0, tested: 0, outcomes: { success: 0, mixed: 0, failed: 0 },
        replicationsRun: 0, notices: chance(rng, 0.06) ? 1 : 0, years: [],
      } });
    }
  }
  return staff;
}

/** Deals out what X-ray authors have not used of the totals, so each department and institution matches its configuration. */
function dealTotals(rng: Rng, roster: Roster, staff: Placed[]) {
  const groups = roster.departments.filter(d => d.outcomes).map(d => ({ members: staff.filter(s => s.dept === d), outcomes: d.outcomes! }));
  const rest = staff.filter(s => !s.dept.outcomes);
  if (rest.length) groups.push({ members: rest, outcomes: roster.outcomes });

  const unset = staff.filter(s => !s.r.papers);
  const papers = apportion(roster.papers - sumOf(staff, s => s.r.papers), unset.map(({ r }) => (LAST_YEAR + 1 - r.firstYear) * (1 + rng() * 2.4)), 3);
  unset.forEach(({ r }, i) => { r.papers = papers[i]; });

  const shareCitations = (members: Placed[], total: number) => {
    const free = members.filter(s => !s.r.profileId);
    const shares = apportion(total - sumOf(members, s => s.r.citations), free.map(({ r }) => r.papers * (0.5 + rng())));
    free.forEach(({ r }, i) => { r.citations = shares[i]; });
  };
  const fixed = roster.departments.filter(d => d.citations);
  for (const d of fixed) shareCitations(staff.filter(s => s.dept === d), d.citations!);
  shareCitations(staff.filter(s => !s.dept.citations), roster.citations - sumOf(fixed, d => d.citations!));

  for (const { members, outcomes } of groups) {
    const free = members.map(s => s.r).filter(r => !r.profileId);
    for (const key of OUTCOMES) {
      const left = outcomes[key] - sumOf(members, s => s.r.outcomes[key]);
      if (left < 0) throw new Error(`${roster.id}: X-ray authors already exceed the "${key}" total`);
      for (let i = 0; i < left; i++) {
        const r = pickWeighted(rng, free.filter(x => x.tested < x.papers), x => x.papers * average(x, 0) * (key === 'success' ? average(x, 1) : 1 / average(x, 1)));
        r.outcomes[key]++; r.tested++;
      }
    }
  }

  for (const d of roster.departments) {
    const members = staff.filter(s => s.dept === d).map(s => s.r), free = members.filter(r => !r.profileId);
    const total = d.replicationsRun ?? sumOf(members, r => r.replicationsRun) + Math.round(free.length * 0.55);
    for (let i = sumOf(members, r => r.replicationsRun); i < total; i++) pick(rng, free).replicationsRun++;
  }
}

function buildRoster(roster: Roster, taken: Set<string>): Researcher[] {
  const rng = seeded(`roster-${roster.id}`);
  const staff = buildStaff(rng, roster, taken);
  dealTotals(rng, roster, staff);
  addAffiliations(rng, roster, staff);
  for (const { r } of staff) {
    if (r.profileId) continue;
    r.years = [...yearCounts(rng, r.firstYear, r.papers)].map(([year, papers]) => ({ year, papers, oa: 0, prereg: 0, data: 0, code: 0 }));
  }
  addPractices(roster, staff.map(s => s.r));
  return staff.map(s => s.r).sort((a, b) => a.name.localeCompare(b.name));
}

function partnersOf(id: string): Partner[] {
  const linked = LINKS.filter(([a, b]) => a === id || b === id).map(([a, b, papers]): Partner => {
    const other = INSTITUTIONS.find(i => i.id === (a === id ? b : a))!;
    return { name: other.name, country: other.country, papers, institutionId: other.id };
  });
  return [...linked, ...EXTERNAL.filter(([owner]) => owner === id).map(([, p]) => p)].sort((a, b) => b.papers - a.papers);
}

const taken = new Set([...CONTACT_NAMES, ...ROSTERS.flatMap(r => r.departments.flatMap(d => (d.people ?? []).map(p => p[0])))]);

export const INSTITUTION_PROFILES: InstitutionProfile[] = ROSTERS.map(r => ({
  institution: INSTITUTIONS.find(i => i.id === r.id)!, type: r.type, city: r.city, researchers: buildRoster(r, taken), partners: partnersOf(r.id),
}));
