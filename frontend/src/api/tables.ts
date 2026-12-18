import apiClient from './client'
import type { Sale, SaleInput } from './pos'

/** Producto de una cuenta abierta, con el precio vigente (vista previa: el precio final lo pone el cobro). */
export interface TabLine {
  item: number
  name: string
  unit: string
  unit_symbol: string
  price: string
  tax_rate: string
  quantity: string
}

export interface OpenTab {
  id: number
  table: number | null
  name: string
  status: 'open' | 'paid' | 'cancelled'
  version: number
  opened_at: string
  opened_by_name: string | null
  lines: TabLine[]
  sale: number | null
  sale_number: string | null
}

export interface DiningTable {
  id: number
  name: string
  sort: number
  tab: OpenTab | null
}

export interface TablesBoard {
  tables: DiningTable[]
  named_tabs: OpenTab[]
}

export const tablesApi = {
  board: async (): Promise<TablesBoard> => (await apiClient.get<TablesBoard>('/tables/')).data,
  createTables: async (count: number): Promise<TablesBoard> =>
    (await apiClient.post<TablesBoard>('/tables/', { count })).data,
  open: async (body: { table?: number; name?: string }): Promise<OpenTab> =>
    (await apiClient.post<OpenTab>('/tables/tabs/', body)).data,
  get: async (id: number): Promise<OpenTab> => (await apiClient.get<OpenTab>(`/tables/tabs/${id}/`)).data,
  setLines: async (id: number, version: number, lines: { item: number; quantity: string }[]): Promise<OpenTab> =>
    (await apiClient.put<OpenTab>(`/tables/tabs/${id}/lines/`, { version, lines })).data,
  charge: async (id: number, payload: Omit<SaleInput, 'lines'>): Promise<Sale> =>
    (await apiClient.post<Sale>(`/tables/tabs/${id}/charge/`, payload)).data,
  cancel: async (id: number, reason: string): Promise<OpenTab> =>
    (await apiClient.post<OpenTab>(`/tables/tabs/${id}/cancel/`, { reason })).data,
}
