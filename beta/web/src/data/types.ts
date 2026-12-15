export type ReplicationOutcome = 'success' | 'mixed' | 'inconclusive' | 'failed';
export type ReproductionOutcome = 'reproduced' | 'partially' | 'not_reproduced';
export type PracticeStatus = 'yes' | 'partial' | 'no' | 'unknown';
export type PracticeKey =
  | 'preregistration' | 'registered_report' | 'open_data' | 'open_code'
  | 'open_materials' | 'open_access' | 'coi_statement' | 'reporting_guideline';
export type IntegrityKind = 'correction' | 'expression_of_concern' | 'retraction';
export type PubPeerSentiment = 'positive' | 'neutral' | 'critical';
export type PubPeerTopic = 'statistics' | 'image' | 'data' | 'methods' | 'interpretation' | 'praise' | 'question';
export type AuthorPosition = 'first' | 'middle' | 'last';

export interface Institution {
  id: string;
  name: string;
  /** ISO 3166-1 alpha-2. */
  country: string;
}

export interface Author {
  id: string;
  name: string;
  institutionId: string;
  department: string;
}

export interface EffectSize {
  metric: string;
  value: number;
  ciLow: number;
  ciHigh: number;
  n: number;
}

export interface PaperAuthor {
  authorId: string;
  position: AuthorPosition;
  corresponding?: boolean;
  roles?: string[];
}

export interface Replication {
  id: string;
  label: string;
  year: number;
  kind: 'direct' | 'close' | 'conceptual';
  outcome: ReplicationOutcome;
  effect: EffectSize;
  labs: number;
  preregistered: boolean;
  registeredReport: boolean;
  quote: string;
  /** Only authors who have a record in the sample data. */
  authorIds: string[];
}

export interface Reproduction {
  id: string;
  label: string;
  year: number;
  kind: 'computational' | 'robustness' | 'multiverse';
  outcome: ReproductionOutcome;
  note: string;
}

export interface Commentary {
  id: string;
  kind: 'critique' | 'commentary' | 'meta_analysis';
  label: string;
  year: number;
  stance: 'supports' | 'neutral' | 'questions';
  note: string;
  pooled?: EffectSize;
}

export interface IntegrityEvent {
  /** ISO date. */
  date: string;
  kind: IntegrityKind;
  reason: string;
  noticeDoi?: string;
}

export interface StatCheck {
  label: string;
  reportedP: number;
  recomputedP: number;
  decisionError: boolean;
}

export interface Practice {
  key: PracticeKey;
  status: PracticeStatus;
  note?: string;
}

export interface PubPeerComment {
  id: string;
  /** ISO date. */
  date: string;
  commenter: string;
  sentiment: PubPeerSentiment;
  topics: PubPeerTopic[];
  excerpt: string;
  isAuthorResponse: boolean;
}

export interface CitationYear {
  year: number;
  supporting: number;
  contrasting: number;
  mentioning: number;
}

export interface Attention {
  news: number;
  policy: number;
  syllabi: number;
  wikipedia: number;
  socialPosts: number;
}

export interface Paper {
  /** Lower case, without a resolver prefix. */
  doi: string;
  title: string;
  type: string;
  year: number;
  /** ISO date. */
  published: string;
  venue: { name: string };
  abstract: string;
  claim: string;
  topics: string[];
  funding: string[];
  authors: PaperAuthor[];
  design: { kind: string; n: number; population: string; powerForReplicationEffect: number | null };
  originalEffect: EffectSize;
  replications: Replication[];
  reproductions: Reproduction[];
  commentaries: Commentary[];
  integrity: IntegrityEvent[];
  statChecks: StatCheck[];
  practices: Practice[];
  pubpeer: { url: string; comments: PubPeerComment[] };
  citations: CitationYear[];
  attention: Attention;
  lighthouseEffect?: { name: string; discipline: string; cluster: string };
  predictedReplicability?: { value: number; method: string };
}

export type WorkReplicationStatus = 'untested' | 'success' | 'mixed' | 'failed';

export interface AuthorWork {
  doi: string;
  title: string;
  year: number;
  venue: string;
  topic: string;
  citations: number;
  position: AuthorPosition;
  coauthorIds: string[];
  replication: { status: WorkReplicationStatus; count: number };
  /** Set when the work replicates somebody else's study. */
  replicates?: { targetLabel: string; outcome: ReplicationOutcome };
  openAccess: boolean;
  preregistered: boolean;
  registeredReport: boolean;
  openData: boolean;
  openCode: boolean;
  integrity?: IntegrityKind;
  /** True when a full evidence profile exists at /paper/<doi>. */
  hasProfile: boolean;
}

export interface Affiliation {
  institutionId: string;
  department: string;
  role: string;
  from: number;
  /** null for the current position. */
  to: number | null;
}

export interface Coauthor {
  id: string;
  name: string;
  institutionId: string;
  hasProfile: boolean;
}

export interface AuthorProfile {
  author: Author;
  nameVariants: string[];
  affiliations: Affiliation[];
  works: AuthorWork[];
  coauthors: Coauthor[];
  citationsByYear: { year: number; citations: number }[];
}

export interface ResearcherYear {
  year: number;
  papers: number;
  oa: number;
  prereg: number;
  data: number;
  code: number;
}

export interface Researcher {
  id: string;
  name: string;
  /** Affiliation strings as printed on papers; departments are derived from these. */
  rawAffiliations: string[];
  topics: string[];
  firstYear: number;
  papers: number;
  citations: number;
  tested: number;
  outcomes: { success: number; mixed: number; failed: number };
  replicationsRun: number;
  notices: number;
  years: ResearcherYear[];
  /** Author id when the researcher has an X-ray. */
  profileId?: string;
}

export interface Partner {
  name: string;
  country: string;
  papers: number;
  /** Set when the partner has its own page. */
  institutionId?: string;
}

export interface InstitutionProfile {
  institution: Institution;
  type: string;
  city: string;
  researchers: Researcher[];
  partners: Partner[];
}
