import type { Author, CitationYear, EffectSize, Institution, Paper, PubPeerComment, PubPeerSentiment, PubPeerTopic } from './types';

export const INSTITUTIONS: Institution[] = [
  { id: 'i-greywater', name: 'Greywater College', country: 'GB' },
  { id: 'i-halden', name: 'Halden Institute of Technology', country: 'DE' },
  { id: 'i-kawanami', name: 'Kawanami University', country: 'JP' },
  { id: 'i-lakeshore', name: 'Lakeshore State University', country: 'US' },
  { id: 'i-mirovia', name: 'Mirovia Institute for Social Research', country: 'AT' },
  { id: 'i-pacifica', name: 'Pacifica Coast University', country: 'US' },
  { id: 'i-rijnmond', name: 'Rijnmond University', country: 'NL' },
  { id: 'i-valealto', name: 'Universidade de Vale Alto', country: 'BR' },
  { id: 'i-northbridge', name: 'University of Northbridge', country: 'GB' },
];

export const AUTHORS: Author[] = [
  { id: 'a-rehbein', name: 'Tomasz Rehbein', institutionId: 'i-halden', department: 'Department of Cognitive Science' },
  { id: 'a-nakamura', name: 'Aiko Nakamura-Holt', institutionId: 'i-kawanami', department: 'Graduate School of Education' },
  { id: 'a-lindqvist', name: 'Mara Lindqvist', institutionId: 'i-northbridge', department: 'School of Psychology' },
  { id: 'a-lima', name: 'Lucas Ferreira Lima', institutionId: 'i-valealto', department: 'Instituto de Psicologia' },
  { id: 'a-marchetti', name: 'Sofia Marchetti', institutionId: 'i-mirovia', department: 'Sociology Unit' },
  { id: 'a-okafor', name: 'Daniel Okafor', institutionId: 'i-lakeshore', department: 'Department of Psychology' },
  { id: 'a-vos', name: 'Pieter Vos', institutionId: 'i-rijnmond', department: 'Department of Social Psychology' },
  { id: 'a-venkataraman', name: 'Meera Venkataraman', institutionId: 'i-pacifica', department: 'Department of Psychology' },
  { id: 'a-brandt', name: 'Jonas Brandt', institutionId: 'i-halden', department: 'Department of Psychology' },
];

const ci = (value: number, ciLow: number, ciHigh: number, n: number): EffectSize => ({ metric: 'd', value, ciLow, ciHigh, n });

/** Cohen's d for two equal groups, with its large-sample 95% CI. */
function d(value: number, n: number): EffectSize {
  const half = 1.96 * Math.sqrt(4 / n + value ** 2 / (2 * n));
  return ci(value, value - half, value + half, n);
}

/** One [supporting, contrasting, total] triple per year. */
const citations = (from: number, rows: [number, number, number][]): CitationYear[] =>
  rows.map(([supporting, contrasting, total], i) => ({ year: from + i, supporting, contrasting, mentioning: total - supporting - contrasting }));

type CommentRow = [date: string, commenter: string, kind: PubPeerSentiment | 'author', topics: PubPeerTopic[], excerpt: string];
const comments = (prefix: string, rows: CommentRow[]): PubPeerComment[] =>
  rows.map(([date, commenter, kind, topics, excerpt], i) => ({
    id: `${prefix}-c${i + 1}`, date, commenter, topics, excerpt,
    sentiment: kind === 'author' ? 'neutral' : kind, isAuthorResponse: kind === 'author',
  }));

const retrievalPractice: Paper = {
  doi: '10.5555/lhb.2012.0417',
  title: 'Retrieval practice improves delayed recall of word lists more than restudy',
  type: 'journal-article',
  year: 2012,
  published: '2012-03-14',
  venue: { name: 'Example Journal of Memory and Cognition' },
  abstract: 'Seventy-two students learned word lists and then either restudied them or practised recalling them for the same amount of time. One week later, the group that had practised retrieval recalled more words. The benefit did not depend on initial learning, which suggests that retrieval itself strengthens memory.',
  claim: 'Practising retrieval produces better recall after a delay than spending the same time restudying.',
  topics: ['Memory', 'Learning'],
  funding: ['Sample Council for Cognitive Research (invented)'],
  authors: [
    { authorId: 'a-rehbein', position: 'first', corresponding: true, roles: ['Conceptualization', 'Formal analysis', 'Writing'] },
    { authorId: 'a-nakamura', position: 'middle', roles: ['Investigation'] },
    { authorId: 'a-lindqvist', position: 'last', roles: ['Supervision', 'Writing – review'] },
  ],
  design: { kind: 'Between-subjects experiment, 1-week delay', n: 72, population: 'Undergraduate students', powerForReplicationEffect: 0.58 },
  originalEffect: ci(0.62, 0.31, 0.93, 72),
  replications: [
    { id: 'rp-r1', label: 'Lima & Vos 2014', year: 2014, kind: 'direct', outcome: 'success', effect: ci(0.51, 0.18, 0.84, 96), labs: 1,
      preregistered: false, registeredReport: false, authorIds: ['a-lima', 'a-vos'],
      quote: 'Participants who practised retrieval again recalled more words after one week.' },
    { id: 'rp-r2', label: 'Okafor et al. 2016', year: 2016, kind: 'close', outcome: 'success', effect: ci(0.44, 0.21, 0.67, 210), labs: 1,
      preregistered: true, registeredReport: false, authorIds: ['a-okafor'],
      quote: 'The advantage of retrieval over restudy was present in an online sample.' },
    { id: 'rp-r3', label: 'Venkataraman & Brandt 2017', year: 2017, kind: 'conceptual', outcome: 'mixed', effect: ci(0.22, -0.04, 0.48, 230), labs: 1,
      preregistered: true, registeredReport: false, authorIds: ['a-venkataraman', 'a-brandt'],
      quote: 'Retrieval helped recall of facts, but not inferences drawn from the same texts.' },
    { id: 'rp-r4', label: 'Many Labs Memory 2018', year: 2018, kind: 'direct', outcome: 'success', effect: ci(0.48, 0.40, 0.56, 1260), labs: 14,
      preregistered: true, registeredReport: true, authorIds: ['a-vos'],
      quote: 'The effect was found in 13 of 14 laboratories, somewhat smaller than first reported.' },
    { id: 'rp-r5', label: 'Marchetti 2021', year: 2021, kind: 'close', outcome: 'success', effect: ci(0.53, 0.27, 0.79, 240), labs: 1,
      preregistered: true, registeredReport: false, authorIds: ['a-marchetti'],
      quote: 'Older adults benefited from retrieval practice to a similar degree.' },
  ],
  reproductions: [
    { id: 'rp-p1', label: 'Vos 2019', year: 2019, kind: 'computational', outcome: 'reproduced', note: 'All reported statistics re-derived from the shared data.' },
    { id: 'rp-p2', label: 'Brandt 2022', year: 2022, kind: 'robustness', outcome: 'reproduced', note: 'Effect stable across alternative exclusion rules and scoring methods.' },
  ],
  commentaries: [
    { id: 'rp-m1', kind: 'commentary', label: 'Haddad 2019', year: 2019, stance: 'neutral', note: 'Asks how far results from word lists extend to classroom material.' },
    { id: 'rp-m2', kind: 'meta_analysis', label: 'Lindqvist & Okafor 2020', year: 2020, stance: 'supports', note: 'Finds a moderate, consistent advantage of retrieval over restudy.', pooled: ci(0.47, 0.39, 0.55, 8640) },
  ],
  integrity: [],
  statChecks: [
    { label: 'Delayed recall: t(70) = 3.13', reportedP: 0.003, recomputedP: 0.0025, decisionError: false },
    { label: 'Items forgotten: t(70) = 2.73', reportedP: 0.008, recomputedP: 0.008, decisionError: false },
    { label: 'Recall order: t(70) = 2.63', reportedP: 0.01, recomputedP: 0.0105, decisionError: false },
    { label: 'Confidence: t(70) = 2.64', reportedP: 0.01, recomputedP: 0.0102, decisionError: false },
    { label: 'Intrusions: t(70) = 2.06', reportedP: 0.04, recomputedP: 0.0431, decisionError: false },
    { label: 'Initial learning: t(70) = 0.40', reportedP: 0.68, recomputedP: 0.6904, decisionError: false },
  ],
  practices: [
    { key: 'preregistration', status: 'no' },
    { key: 'registered_report', status: 'no' },
    { key: 'open_data', status: 'yes', note: 'Trial-level data' },
    { key: 'open_code', status: 'partial', note: 'Main analysis only' },
    { key: 'open_materials', status: 'yes', note: 'Word lists and instructions' },
    { key: 'open_access', status: 'yes' },
    { key: 'coi_statement', status: 'yes' },
    { key: 'reporting_guideline', status: 'unknown' },
  ],
  pubpeer: {
    url: 'https://pubpeer.com',
    comments: comments('rp', [
      ['2013-05-02', 'Aster lucidum', 'neutral', ['question'], 'Were participants told about the final test in advance? That could change how they study.'],
      ['2013-05-20', 'Tomasz Rehbein (author)', 'author', ['methods'], 'They were not; the instructions are in Supplement B. We also checked recall of unpractised items and found no difference.'],
      ['2016-11-08', 'Salvia orbis', 'positive', ['praise', 'data'], 'Re-ran the main analysis on the posted data; numbers match the paper exactly. Nice to see trial-level data shared.'],
      ['2019-02-14', 'Carex minor', 'positive', ['praise'], 'The Many Labs result is a good illustration of an effect that survives but shrinks.'],
    ]),
  },
  citations: citations(2012, [
    [4, 0, 12], [7, 0, 19], [9, 0, 25], [12, 0, 33], [14, 0, 39], [17, 3, 49], [20, 1, 54],
    [22, 2, 61], [25, 3, 70], [27, 1, 74], [30, 2, 82], [33, 3, 90], [35, 1, 94], [38, 2, 103],
  ]),
  attention: { news: 23, policy: 4, syllabi: 57, wikipedia: 3, socialPosts: 410 },
  lighthouseEffect: { name: 'Testing effect', discipline: 'Cognitive Psychology', cluster: 'Memory and learning' },
  predictedReplicability: { value: 0.78, method: 'Prediction market (sample)' },
};

const valuesAffirmation: Paper = {
  doi: '10.5555/lhb.2010.0093',
  title: 'A brief values-affirmation exercise eliminates stereotype threat in arithmetic performance',
  type: 'journal-article',
  year: 2010,
  published: '2010-09-03',
  venue: { name: 'Example Review of Social Behaviour' },
  abstract: 'Eighty students wrote for ten minutes about a value that mattered to them, or about one that did not, before taking an arithmetic test described as showing group differences. The gap between groups disappeared after the affirmation exercise. A short writing task may therefore protect performance under stereotype threat.',
  claim: 'Writing briefly about personal values removes the effect of stereotype threat on arithmetic tests.',
  topics: ['Stereotype threat', 'Self-affirmation'],
  funding: ['No funding statement in the paper'],
  authors: [
    { authorId: 'a-venkataraman', position: 'first', corresponding: true, roles: ['Conceptualization', 'Investigation', 'Writing'] },
    { authorId: 'a-lima', position: 'middle', roles: ['Formal analysis'] },
    { authorId: 'a-okafor', position: 'last', roles: ['Supervision'] },
  ],
  design: { kind: 'Between-subjects experiment', n: 80, population: 'Undergraduate students', powerForReplicationEffect: 0.05 },
  originalEffect: d(0.49, 80),
  replications: [
    { id: 'va-r1', label: 'Haddad & Quint 2013', year: 2013, kind: 'direct', outcome: 'success', effect: d(0.41, 110), labs: 1,
      preregistered: false, registeredReport: false, authorIds: [],
      quote: 'Affirmed participants solved more problems than controls under threat instructions.' },
    { id: 'va-r2', label: 'Brandt et al. 2015', year: 2015, kind: 'direct', outcome: 'failed', effect: d(0.05, 214), labs: 1,
      preregistered: true, registeredReport: false, authorIds: ['a-brandt'],
      quote: 'The affirmation exercise did not change arithmetic performance.' },
    { id: 'va-r3', label: 'Marchetti & Vos 2017', year: 2017, kind: 'conceptual', outcome: 'failed', effect: d(0.02, 560), labs: 2,
      preregistered: false, registeredReport: false, authorIds: ['a-marchetti', 'a-vos'],
      quote: 'In secondary schools we found no difference between affirmation and control essays.' },
    { id: 'va-r4', label: 'Many Classrooms 2019', year: 2019, kind: 'direct', outcome: 'failed', effect: d(0.03, 1966), labs: 18,
      preregistered: true, registeredReport: true, authorIds: ['a-brandt'],
      quote: 'Across 18 sites the effect was close to zero, and so was the threat effect itself.' },
  ],
  reproductions: [
    { id: 'va-p1', label: 'Vos 2016', year: 2016, kind: 'computational', outcome: 'partially', note: 'The main means reproduce, but two secondary tests do not.' },
    { id: 'va-p2', label: 'Nakamura-Holt 2018', year: 2018, kind: 'robustness', outcome: 'not_reproduced', note: 'The effect depends on excluding nine participants for reasons not given in the paper.' },
  ],
  commentaries: [
    { id: 'va-m1', kind: 'critique', label: 'Petrakis 2014', year: 2014, stance: 'questions', note: 'Argues that the sample is too small to show that a gap was eliminated.' },
    { id: 'va-m2', kind: 'meta_analysis', label: 'Eklund & Falk 2021', year: 2021, stance: 'neutral', note: 'Finds a small average effect that varies widely between settings.', pooled: d(0.11, 5210) },
  ],
  integrity: [
    { date: '2016-06-21', kind: 'correction', reason: 'A p-value in Table 2 was corrected and the exclusion rule was added to the method section.', noticeDoi: '10.5555/lhb.2016.c012' },
  ],
  statChecks: [
    { label: 'Threat × affirmation: t(78) = 2.21', reportedP: 0.03, recomputedP: 0.03, decisionError: false },
    { label: 'Accuracy under threat: t(78) = 1.84', reportedP: 0.04, recomputedP: 0.0696, decisionError: true },
    { label: 'Test anxiety: t(78) = 2.02', reportedP: 0.047, recomputedP: 0.0468, decisionError: false },
    { label: 'Domain identification: t(78) = 2.37', reportedP: 0.012, recomputedP: 0.0203, decisionError: false },
    { label: 'Belonging: t(78) = 1.71', reportedP: 0.06, recomputedP: 0.0912, decisionError: false },
    { label: 'Effort: t(78) = 0.88', reportedP: 0.38, recomputedP: 0.3816, decisionError: false },
  ],
  practices: [
    { key: 'preregistration', status: 'no' },
    { key: 'registered_report', status: 'no' },
    { key: 'open_data', status: 'partial', note: 'Summary data shared on request' },
    { key: 'open_code', status: 'no' },
    { key: 'open_materials', status: 'yes', note: 'Writing prompts in the appendix' },
    { key: 'open_access', status: 'no' },
    { key: 'coi_statement', status: 'no' },
    { key: 'reporting_guideline', status: 'no' },
  ],
  pubpeer: {
    url: 'https://pubpeer.com',
    comments: comments('va', [
      ['2011-04-18', 'Luzula alba', 'positive', ['praise'], 'A simple exercise with clear instructions. Easy to try in class.'],
      ['2013-10-07', 'Festuca rubra', 'critical', ['statistics'], 'The p-value for accuracy under threat does not match its t statistic.'],
      ['2013-10-29', 'Meera Venkataraman (author)', 'author', ['statistics'], 'Thank you, we are checking the original output and will ask for a correction if needed.'],
      ['2015-03-12', 'Carex minor', 'critical', ['data'], 'The degrees of freedom imply nine fewer participants than the method section reports.'],
      ['2015-04-02', 'Meera Venkataraman (author)', 'author', ['data', 'methods'], 'Nine participants did not finish the writing task. This should have been stated.'],
      ['2016-01-25', 'Silene nivalis', 'neutral', ['question'], 'Was the test described as diagnostic in the control condition too?'],
      ['2017-09-14', 'Aster lucidum', 'critical', ['methods', 'statistics'], 'With 80 people in four cells this design could only detect a very large interaction.'],
      ['2019-11-30', 'Juncus tenax', 'critical', ['interpretation'], '“Eliminates” is hard to defend after the 18-site result.'],
      ['2021-06-08', 'Viola montis', 'neutral', ['interpretation'], 'The classroom studies measure grades rather than test scores, so the outcomes differ.'],
    ]),
  },
  citations: citations(2010, [
    [1, 0, 4], [7, 0, 19], [13, 0, 36], [18, 1, 51], [20, 3, 62], [18, 7, 68], [15, 10, 66], [12, 13, 63],
    [10, 14, 58], [7, 17, 55], [5, 19, 49], [4, 16, 42], [4, 13, 37], [3, 11, 32], [3, 9, 28], [2, 8, 24],
  ]),
  attention: { news: 41, policy: 7, syllabi: 33, wikipedia: 2, socialPosts: 920 },
  lighthouseEffect: { name: 'Values affirmation', discipline: 'Social Psychology', cluster: 'Stereotype threat' },
  predictedReplicability: { value: 0.29, method: 'Prediction market (sample)' },
};

const citrusScent: Paper = {
  doi: '10.5555/lhb.2015.0228',
  title: 'Ambient citrus scent increases charitable donations in a supermarket field experiment',
  type: 'journal-article',
  year: 2015,
  published: '2015-06-22',
  venue: { name: 'Example Letters in Consumer Behaviour' },
  abstract: 'We diffused a light citrus scent near the exit of a supermarket on alternating days and counted donations to a charity box. Shoppers gave more on scented days. The result suggests that clean scents make moral goals more accessible outside the laboratory.',
  claim: 'A citrus scent in a shop makes people donate more to charity.',
  topics: ['Embodied cognition', 'Prosocial behaviour', 'Field experiments'],
  funding: ['Example Retail Research Fund (invented)'],
  authors: [
    { authorId: 'a-lima', position: 'first', corresponding: true, roles: ['Conceptualization', 'Investigation', 'Writing'] },
    { authorId: 'a-marchetti', position: 'middle', roles: ['Formal analysis'] },
    { authorId: 'a-rehbein', position: 'last', roles: ['Writing – review'] },
  ],
  design: { kind: 'Field experiment, alternating days', n: 180, population: 'Supermarket shoppers', powerForReplicationEffect: 0.14 },
  originalEffect: d(0.43, 180),
  replications: [
    { id: 'cs-r1', label: 'Okafor & Brandt 2018', year: 2018, kind: 'direct', outcome: 'failed', effect: d(0.04, 620), labs: 3,
      preregistered: true, registeredReport: true, authorIds: ['a-okafor', 'a-brandt'],
      quote: 'Donations did not differ between scented and unscented days in any of the three shops.' },
  ],
  reproductions: [
    { id: 'cs-p1', label: 'Vos 2018', year: 2018, kind: 'computational', outcome: 'not_reproduced', note: 'The daily totals in the shared file do not add up to the totals in the paper.' },
  ],
  commentaries: [],
  integrity: [
    { date: '2018-11-12', kind: 'expression_of_concern', reason: 'The journal is looking into the origin of the donation records.', noticeDoi: '10.5555/lhb.2018.e004' },
    { date: '2019-06-21', kind: 'retraction', reason: 'The donation records contain duplicated days and the original logs could not be provided.', noticeDoi: '10.5555/lhb.2019.r007' },
  ],
  statChecks: [
    { label: 'Amount donated: t(178) = 2.86', reportedP: 0.005, recomputedP: 0.0047, decisionError: false },
    { label: 'Number of donors: t(178) = 2.50', reportedP: 0.013, recomputedP: 0.0133, decisionError: false },
    { label: 'Time in shop: t(178) = 1.12', reportedP: 0.26, recomputedP: 0.2642, decisionError: false },
    { label: 'Basket value: t(178) = 2.20', reportedP: 0.029, recomputedP: 0.0291, decisionError: false },
  ],
  practices: [
    { key: 'preregistration', status: 'no' },
    { key: 'registered_report', status: 'no' },
    { key: 'open_data', status: 'partial', note: 'Daily totals only' },
    { key: 'open_code', status: 'no' },
    { key: 'open_materials', status: 'no' },
    { key: 'open_access', status: 'yes' },
    { key: 'coi_statement', status: 'no' },
    { key: 'reporting_guideline', status: 'no' },
  ],
  pubpeer: {
    url: 'https://pubpeer.com',
    comments: comments('cs', [
      ['2015-09-10', 'Viola montis', 'positive', ['praise'], 'Good to see this tested with real donations rather than intentions.'],
      ['2017-02-03', 'Juncus tenax', 'critical', ['methods'], 'Alternating days are not random assignment, and weekends fall unevenly between conditions.'],
      ['2018-03-27', 'Salvia orbis', 'critical', ['data'], 'Days 12 to 18 in the shared file are identical to days 40 to 46.'],
      ['2018-04-11', 'Festuca rubra', 'critical', ['data', 'statistics'], 'The daily variance is far lower than donation boxes normally show.'],
      ['2019-07-02', 'Carex minor', 'critical', ['interpretation'], 'Papers that build on this result should now note the retraction.'],
    ]),
  },
  citations: citations(2015, [
    [2, 0, 7], [11, 0, 31], [17, 1, 48], [16, 4, 55], [10, 9, 51], [6, 11, 42], [4, 10, 37], [3, 9, 32], [2, 8, 27], [2, 6, 23], [1, 5, 19],
  ]),
  attention: { news: 64, policy: 2, syllabi: 6, wikipedia: 1, socialPosts: 1580 },
  lighthouseEffect: { name: 'Clean-scent generosity', discipline: 'Marketing', cluster: 'Embodied cognition' },
  predictedReplicability: { value: 0.17, method: 'Prediction market (sample)' },
};

export const PAPERS: Paper[] = [retrievalPractice, valuesAffirmation, citrusScent];
