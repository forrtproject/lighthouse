import { normalizeDoi } from '../lib/doi';
import { AUTHORS, INSTITUTIONS, PAPERS } from './placeholder';
import type { Author, AuthorProfile, Institution, InstitutionProfile, Paper } from './types';

/** Shows the "Sample data" banner; set to false once real sources are connected. */
export const USING_PLACEHOLDER_DATA = true;

export const getAuthor = (id: string): Author | undefined => AUTHORS.find(a => a.id === id);
export const getInstitution = (id: string): Institution | undefined => INSTITUTIONS.find(i => i.id === id);

export const listPapers = async (): Promise<Paper[]> => PAPERS;
export const getPaper = async (doi: string): Promise<Paper | undefined> => PAPERS.find(p => p.doi === normalizeDoi(doi));

export const listAuthors = async (): Promise<Author[]> => [...AUTHORS].sort((a, b) => a.name.localeCompare(b.name));
export const getAuthorProfile = async (id: string): Promise<AuthorProfile | undefined> =>
  (await import('./authorProfiles')).AUTHOR_PROFILES.get(id);

export const listInstitutionProfiles = async (): Promise<InstitutionProfile[]> =>
  (await import('./institutionProfiles')).INSTITUTION_PROFILES;
export const getInstitutionProfile = async (id: string): Promise<InstitutionProfile | undefined> =>
  (await listInstitutionProfiles()).find(p => p.institution.id === id);
