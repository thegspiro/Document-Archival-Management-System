/** Helpers for paginated list endpoints. */
import apiClient from './client';
import type { PaginatedResponse } from '../types/api';

/** Fetch every page of a paginated endpoint and return all items. */
export async function fetchAllPages<T>(url: string, perPage = 100): Promise<T[]> {
  const items: T[] = [];
  let page = 1;
  let pages = 1;
  do {
    const { data } = await apiClient.get<PaginatedResponse<T>>(url, {
      params: { page, per_page: perPage },
    });
    items.push(...data.items);
    pages = data.pages;
    page += 1;
  } while (page <= pages);
  return items;
}
