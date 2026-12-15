interface Vocabulary { causes: string[]; outcomes: string[] }

export const VOCABULARY: Record<string, Vocabulary> = {
  'Memory': {
    causes: ['retrieval practice', 'interleaving', 'feedback timing', 'spaced study', 'sleep', 'context reinstatement'],
    outcomes: ['recognition memory', 'source memory', 'long-term retention', 'delayed recall', 'false memory'],
  },
  'Learning': {
    causes: ['worked examples', 'self-explanation', 'desirable difficulties', 'peer tutoring', 'concept mapping', 'pretesting'],
    outcomes: ['exam performance', 'transfer', 'skill acquisition', 'course completion', 'text comprehension'],
  },
  'Cognitive load': {
    causes: ['element interactivity', 'redundant information', 'split attention', 'segmenting', 'signalling', 'dual-task demands'],
    outcomes: ['problem solving', 'learning efficiency', 'working memory load', 'mental effort', 'comprehension accuracy'],
  },
  'Social cognition': {
    causes: ['first impressions', 'perspective taking', 'social exclusion', 'mood', 'facial similarity', 'shared attention'],
    outcomes: ['trait inference', 'trust judgements', 'empathic accuracy', 'person memory', 'moral judgement'],
  },
  'Motivation': {
    causes: ['goal setting', 'autonomy support', 'mental contrasting', 'performance feedback', 'competition', 'implementation intentions'],
    outcomes: ['persistence', 'intrinsic interest', 'task effort', 'self-control', 'goal attainment'],
  },
  'Stereotype threat': {
    causes: ['identity salience', 'test framing', 'role models', 'group composition', 'diagnostic instructions'],
    outcomes: ['arithmetic performance', 'test anxiety', 'domain identification', 'spatial reasoning', 'sense of belonging'],
  },
  'Self-affirmation': {
    causes: ['values affirmation', 'reflective writing', 'kindness priming', 'social belonging exercises', 'strengths feedback'],
    outcomes: ['defensive processing', 'course grades', 'stress reactivity', 'openness to evidence', 'self-integrity'],
  },
  'Research methods': {
    causes: ['optional stopping', 'attention checks', 'covariate selection', 'online recruitment', 'outlier exclusion', 'measurement error'],
    outcomes: ['false-positive rates', 'effect size estimates', 'data quality', 'statistical power', 'replication success'],
  },
  'Education': {
    causes: ['class size', 'homework', 'teacher training', 'school start times', 'formative assessment'],
    outcomes: ['attendance', 'reading attainment', 'pupil engagement', 'school climate', 'mathematics attainment'],
  },
  'Behavioural economics': {
    causes: ['default options', 'loss framing', 'commitment devices', 'present bias', 'social comparison'],
    outcomes: ['saving', 'risk taking', 'energy use', 'retirement planning', 'labour supply'],
  },
  'Consumer behaviour': {
    causes: ['scarcity cues', 'price framing', 'background music', 'product reviews', 'choice overload', 'packaging colour'],
    outcomes: ['purchase intention', 'willingness to pay', 'brand trust', 'basket size', 'customer satisfaction'],
  },
  'Prosocial behaviour': {
    causes: ['being observed', 'gratitude', 'matching donations', 'reputation', 'group identity', 'time pressure'],
    outcomes: ['charitable giving', 'cooperation', 'helping', 'volunteering', 'blood donation'],
  },
  'Field experiments': {
    causes: ['reminder letters', 'public recognition', 'small incentives', 'signage', 'door-to-door contact', 'personalised messages'],
    outcomes: ['recycling', 'tax compliance', 'museum donations', 'appointment attendance', 'voter turnout'],
  },
  'Health behaviour': {
    causes: ['text-message prompts', 'warning labels', 'portion size', 'activity trackers', 'risk communication'],
    outcomes: ['physical activity', 'fruit consumption', 'medication adherence', 'vaccination uptake', 'sleep duration'],
  },
  'Embodied cognition': {
    causes: ['physical warmth', 'posture', 'ambient scent', 'facial feedback', 'hand clenching'],
    outcomes: ['interpersonal warmth', 'risk judgements', 'creativity', 'self-reported power', 'generosity'],
  },
};

const capitalise = (s: string) => s[0].toUpperCase() + s.slice(1);

export const TITLE_FORMS: ((cause: string, outcome: string) => string)[] = [
  (a, b) => `A meta-analysis of ${a} and ${b}`,
  (a, b) => `${capitalise(a)}, ${b}, and individual differences`,
  (a, b) => `Effects of ${a} on ${b}`,
  (a, b) => `${capitalise(a)} shapes ${b} in adults`,
  (a, b) => `When ${a} fails: boundary conditions for ${b}`,
  (a, b) => `${capitalise(a)} and ${b}: a preregistered study`,
  (a, b) => `Does ${a} improve ${b}? Evidence from three experiments`,
];

export const VENUES = [
  'Example Journal of Memory and Cognition', 'Example Review of Social Behaviour', 'Example Methods Quarterly',
  'Example Letters in Consumer Behaviour', 'Sample Educational Review', 'Sample Proceedings in Learning Science',
  'Sample Journal of Open Psychology',
];

export const FIRST_NAMES = [
  'Anouk', 'Bram', 'Celia', 'Dario', 'Elif', 'Farid', 'Greta', 'Hugo', 'Ines', 'Jonas', 'Kaito', 'Lena', 'Mateo', 'Nadia',
  'Oskar', 'Priya', 'Quentin', 'Rosa', 'Samir', 'Tilda', 'Umar', 'Vera', 'Wanda', 'Yara', 'Zoltan',
];
export const LAST_NAMES = [
  'Aldana', 'Bergstrom', 'Castellan', 'Dvorak', 'Eklund', 'Falk', 'Gallant', 'Haddad', 'Ilves', 'Jansson', 'Kowal', 'Lindahl',
  'Moreau', 'Nwosu', 'Ostrowski', 'Petrakis', 'Quint', 'Rautio', 'Sorensen', 'Teixeira', 'Ulrich', 'Varga', 'Whitlock', 'Yilmaz', 'Zeller',
];
