/** Vocabulary API calls. */
import type { PaginatedResponse } from '../types/api';
import apiClient from './client';

export interface VocabularyDomain {
  id: number;
  name: string;
  description: string | null;
  allows_user_addition: boolean;
}

export interface VocabularyTerm {
  id: number;
  domain_id: number;
  term: string;
  definition: string | null;
  broader_term_id: number | null;
  is_active: boolean;
  sort_order: number;
}

export const vocabularyApi = {
  listDomains: () =>
    apiClient.get<VocabularyDomain[]>('/vocabulary/domains').then((r) => r.data),

  getTerms: async (domainId: number): Promise<VocabularyTerm[]> => {
    const terms: VocabularyTerm[] = [];
    let page = 1;
    let pages = 1;
    do {
      const { data } = await apiClient.get<PaginatedResponse<VocabularyTerm>>(
        `/vocabulary/domains/${domainId}/terms`,
        { params: { page, per_page: 100 } },
      );
      terms.push(...data.items);
      pages = data.pages;
      page += 1;
    } while (page <= pages);
    return terms;
  },

  createTerm: (domainId: number, data: { term: string; definition?: string }) =>
    apiClient.post<VocabularyTerm>(`/vocabulary/domains/${domainId}/terms`, data).then((r) => r.data),

  updateTerm: (id: number, data: Partial<VocabularyTerm>) =>
    apiClient.patch<VocabularyTerm>(`/vocabulary/terms/${id}`, data).then((r) => r.data),

  deleteTerm: (id: number) =>
    apiClient.delete(`/vocabulary/terms/${id}`),

  mergeTerm: (id: number, intoTermId: number) =>
    apiClient.post(`/vocabulary/terms/${id}/merge`, { into_term_id: intoTermId }).then((r) => r.data),
};
