import { create } from 'zustand'
import type { POSItem } from '@/api/pos'
import type { OpenTab } from '@/api/tables'
import type { CartLine } from '@/lib/pos'
import { isWholeUnit } from '@/lib/pos'

/** Cuenta de mesa cargada en el carrito (bares y restaurantes con el módulo Mesas). */
export interface TabRef {
  id: number
  name: string
  version: number
  openedAt: string
}

interface CartState {
  lines: CartLine[]
  customer: { id: number; label: string } | null
  // Cuenta de mesa que se está editando, y sus productos tal como están guardados (para saber si hay cambios)
  tab: TabRef | null
  savedKey: string
  add: (item: POSItem, quantity?: number) => void
  setQuantity: (itemId: number, quantity: string) => void
  remove: (itemId: number) => void
  setCustomer: (customer: CartState['customer']) => void
  loadTab: (tab: OpenTab) => void
  clear: () => void
}

/** Clave de lo que hay en el carrito (producto y cantidad), para comparar con lo guardado en la mesa. */
export function linesKey(lines: { itemId: number; quantity: string }[]) {
  return lines.map((l) => `${l.itemId}:${Number(l.quantity)}`).sort().join('|')
}

export function tabToLines(tab: OpenTab): CartLine[] {
  return tab.lines.map((l) => ({
    itemId: l.item, name: l.name, unit: l.unit, unitSymbol: l.unit_symbol, price: l.price, taxRate: l.tax_rate,
    quantity: String(Number(l.quantity)),
  }))
}

/** Carrito del POS (en memoria). Los precios guardados aquí son solo para la vista previa. */
export const useCartStore = create<CartState>((set) => ({
  lines: [],
  customer: null,
  tab: null,
  savedKey: '',
  add: (item, quantity) => set((s) => {
    const step = quantity ?? (isWholeUnit(item.unit) ? 1 : 0.5)
    const existing = s.lines.find((l) => l.itemId === item.id)
    if (existing) {
      return { lines: s.lines.map((l) => (l.itemId === item.id
        ? { ...l, quantity: String(Math.round((Number(l.quantity) + step) * 1000) / 1000) } : l)) }
    }
    return { lines: [...s.lines, { itemId: item.id, name: item.name, unit: item.unit, unitSymbol: item.unit_symbol,
                                   price: item.price, taxRate: item.tax_rate, quantity: String(step) }] }
  }),
  setQuantity: (itemId, quantity) => set((s) => ({
    lines: Number(quantity) > 0 || quantity === ''
      ? s.lines.map((l) => (l.itemId === itemId ? { ...l, quantity } : l))
      : s.lines.filter((l) => l.itemId !== itemId),
  })),
  remove: (itemId) => set((s) => ({ lines: s.lines.filter((l) => l.itemId !== itemId) })),
  setCustomer: (customer) => set({ customer }),
  loadTab: (tab) => {
    const lines = tabToLines(tab)
    set({ lines, customer: null, savedKey: linesKey(lines),
          tab: { id: tab.id, name: tab.name, version: tab.version, openedAt: tab.opened_at } })
  },
  clear: () => set({ lines: [], customer: null, tab: null, savedKey: '' }),
}))
