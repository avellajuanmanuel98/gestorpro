import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Armchair, ArrowLeft, CheckCircle2, Clock, Inbox, Minus, Plus, Printer, Search, ShoppingBasket, Trash2, Wallet, Zap } from 'lucide-react'
import { customersApi } from '@/api/customers'
import { cashApi, salesApi, type POSItem, type Sale } from '@/api/pos'
import { tablesApi, type OpenTab } from '@/api/tables'
import OpenSessionCard from '@/components/pos/OpenSessionCard'
import PaymentModal from '@/components/pos/PaymentModal'
import Receipt, { PrintableReceipt } from '@/components/pos/Receipt'
import TablesBoard from '@/components/pos/TablesBoard'
import Alert from '@/components/ui/Alert'
import Button from '@/components/ui/Button'
import Combobox from '@/components/ui/Combobox'
import EmptyState from '@/components/ui/EmptyState'
import Input from '@/components/ui/Input'
import Modal from '@/components/ui/Modal'
import { Skeleton } from '@/components/ui/Skeleton'
import { formatQty } from '@/lib/catalog'
import { cn } from '@/lib/cn'
import { formatDateTime, formatTime } from '@/lib/dates'
import { finishSaleDrawer, openCashDrawer } from '@/lib/cashDrawer'
import { playCoins } from '@/lib/coinSound'
import { getErrorMessage } from '@/lib/errors'
import { formatCOP } from '@/lib/money'
import { cartTotals, fromCents, isWholeUnit, lineTotals, stepQuantity } from '@/lib/pos'
import { useAuthStore, useCan, useHasModule } from '@/store/authStore'
import { linesKey, useCartStore } from '@/store/cartStore'
import { useDisplayStore } from '@/store/displayStore'
import { toast } from '@/store/toastStore'

const normalize = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()

async function searchCustomers(term: string) {
  const res = await customersApi.list({ search: term || undefined, status: 'active', page_size: 15 })
  return res.results.map((c) => ({ id: c.id, label: c.company_name || c.full_name, description: c.document_number || undefined }))
}

function ProductGrid({ onAdd }: { onAdd: (item: POSItem) => void }) {
  const catalog = useQuery({ queryKey: ['pos-catalog'], queryFn: salesApi.catalog, staleTime: 60_000 })
  const [category, setCategory] = useState<number | 'all'>('all')
  const [term, setTerm] = useState('')
  const searchRef = useRef<HTMLInputElement>(null)

  // F2 enfoca la búsqueda (también sirve para el lector de código de barras)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'F2') { e.preventDefault(); searchRef.current?.focus() } }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const items = useMemo(() => {
    const all = catalog.data?.items ?? []
    const q = normalize(term.trim())
    return all.filter((i) => (category === 'all' || i.category === category)
      && (!q || normalize(i.name).includes(q) || normalize(i.code).includes(q)))
  }, [catalog.data, category, term])

  const addFromSearch = () => {
    const q = normalize(term.trim())
    const exact = catalog.data?.items.find((i) => normalize(i.code) === q)
    const pick = exact ?? (items.length === 1 ? items[0] : undefined)
    if (pick) { onAdd(pick); setTerm('') }
  }

  return (
    <div className="flex flex-col min-h-0 h-full">
      <div className="space-y-3 pb-3">
        <div className="relative">
          <Search size={17} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-subtle pointer-events-none" />
          <input ref={searchRef} value={term} onChange={(e) => setTerm(e.target.value)} autoFocus
                 onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addFromSearch() } }}
                 aria-label="Buscar producto" placeholder="Buscar producto o código  (F2)"
                 className="w-full h-12 pl-10 pr-3 rounded-xl border border-line-strong bg-surface text-[0.9375rem] text-ink placeholder:text-ink-subtle focus:outline-none focus:ring-2 focus:ring-[var(--focus)]" />
        </div>
        <div role="tablist" aria-label="Categorías" className="flex gap-2 overflow-x-auto pb-1 -mx-1 px-1">
          {[{ id: 'all' as const, name: 'Todo' }, ...(catalog.data?.categories ?? [])].map((c) => (
            <button key={c.id} type="button" role="tab" aria-selected={category === c.id} onClick={() => setCategory(c.id)}
                    className={cn('shrink-0 h-10 px-4 rounded-full text-sm font-medium transition-colors',
                      category === c.id ? 'bg-ink text-canvas' : 'bg-surface border border-line text-ink-muted hover:text-ink')}>
              {c.name}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto -mx-1 px-1 pb-2">
        {catalog.isLoading ? (
          <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-4 gap-3">
            {Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} height={96} />)}
          </div>
        ) : !items.length ? (
          <EmptyState compact title={term ? 'Sin coincidencias' : 'No hay productos para vender'}
                      description={term ? 'Prueba con otro nombre o código.' : 'Crea productos activos en el catálogo.'} />
        ) : (
          <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-4 gap-3">
            {items.map((item) => {
              const out = item.tracks_stock && Number(item.stock) <= 0
              return (
                <button key={item.id} type="button" onClick={() => onAdd(item)}
                        className="group text-left min-h-24 rounded-2xl border border-line bg-surface p-3.5 flex flex-col justify-between
                                   hover:border-primary hover:shadow-overlay active:scale-[0.98] transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus)]">
                  <span className="text-sm font-medium text-ink leading-snug line-clamp-2">{item.name}</span>
                  <span className="mt-2 flex items-end justify-between gap-2">
                    <span className="text-base font-semibold text-ink num">{formatCOP(item.price_with_tax)}
                      {item.unit !== 'und' && <span className="text-xs font-normal text-ink-subtle"> /{item.unit_symbol}</span>}</span>
                    {item.tracks_stock && (
                      <span className={cn('text-[0.6875rem] num', out ? 'text-warning' : 'text-ink-subtle')}>
                        {out ? 'Sin registro' : formatQty(item.stock, item.unit_symbol)}
                      </span>
                    )}
                  </span>
                </button>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}

interface TabActions {
  onSave: () => void
  onBack: () => void
  onPreBill: () => void
  onCancel: () => void
  saving: boolean
}

function Cart({ sessionLabel, onCharge, tabActions }: { sessionLabel: string; onCharge: () => void; tabActions?: TabActions }) {
  const { lines, customer, setQuantity, remove, setCustomer, clear, tab, savedKey } = useCartStore()
  const dirty = tab !== null && linesKey(lines) !== savedKey
  const totals = cartTotals(lines)
  const count = lines.reduce((n, l) => n + (isWholeUnit(l.unit) ? Number(l.quantity) : 1), 0)
  const userName = useAuthStore((st) => st.session?.user.full_name ?? '')

  return (
    <div className="flex flex-col h-full min-h-0 bg-surface border border-line rounded-2xl">
      <div className="px-4 pt-4 pb-3 border-b border-line space-y-3">
        <div className="flex items-center justify-between gap-2">
          {tab ? (
            <div className="min-w-0">
              <h2 className="text-lg font-semibold text-primary-ink truncate">{tab.name}</h2>
              <p className="text-xs text-ink-muted flex items-center gap-1"><Clock size={12} /> Abierta {formatTime(tab.openedAt)}
                {dirty && <span className="text-warning font-medium"> · cambios sin guardar</span>}</p>
            </div>
          ) : <h2 className="text-base font-semibold text-ink">Venta actual</h2>}
          <Link to="/cash" className="text-xs text-ink-muted hover:text-ink inline-flex items-center gap-1"><Wallet size={13} />{sessionLabel}</Link>
        </div>
        <button type="button" onClick={() => openCashDrawer(userName)} title="Abre el cajón monedero (sin papel si el Conector de Miga está instalado)"
                className="w-full h-9 rounded-lg border border-line-strong text-sm text-ink hover:bg-surface-muted inline-flex items-center justify-center gap-1.5">
          <Inbox size={15} /> Abrir cajón
        </button>
        <Combobox label="Cliente" value={customer} onChange={setCustomer} search={searchCustomers} queryKey="pos-customers"
                  placeholder="Consumidor final" />
      </div>

      <div className="flex-1 overflow-y-auto">
        {!lines.length ? (
          <EmptyState compact icon={<ShoppingBasket size={20} />} title="Toca un producto para agregarlo"
                      description="Con el buscador y Enter también puedes agregar por código." />
        ) : (
          <ul className="divide-y divide-line">
            {lines.map((line) => (
              <li key={line.itemId} className="px-4 py-3">
                <div className="flex items-start justify-between gap-2">
                  <p className="text-sm font-medium text-ink leading-snug">{line.name}</p>
                  <p className="text-sm font-semibold text-ink num">{formatCOP(fromCents(lineTotals(line).total))}</p>
                </div>
                <div className="mt-2 flex items-center gap-2">
                  <button type="button" aria-label={`Quitar uno de ${line.name}`} onClick={() => setQuantity(line.itemId, stepQuantity(line, -1))}
                          className="w-10 h-10 rounded-xl border border-line-strong flex items-center justify-center text-ink hover:bg-surface-muted"><Minus size={16} /></button>
                  <input aria-label={`Cantidad de ${line.name}`} inputMode="decimal" value={line.quantity}
                         onChange={(e) => setQuantity(line.itemId, e.target.value.replace(',', '.'))}
                         className="w-16 h-10 rounded-xl border border-line-strong bg-surface text-center text-sm num text-ink" />
                  <button type="button" aria-label={`Agregar uno de ${line.name}`} onClick={() => setQuantity(line.itemId, stepQuantity(line, 1))}
                          className="w-10 h-10 rounded-xl border border-line-strong flex items-center justify-center text-ink hover:bg-surface-muted"><Plus size={16} /></button>
                  <span className="text-xs text-ink-subtle">{line.unitSymbol}</span>
                  <button type="button" aria-label={`Eliminar ${line.name}`} onClick={() => remove(line.itemId)}
                          className="ml-auto w-10 h-10 rounded-xl flex items-center justify-center text-ink-subtle hover:text-danger hover:bg-danger-soft"><Trash2 size={16} /></button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="border-t border-line p-4 space-y-3">
        <div className="space-y-1 text-sm">
          <p className="flex justify-between text-ink-muted"><span>Subtotal</span><span className="num">{formatCOP(fromCents(totals.subtotal))}</span></p>
          {totals.tax > 0 && <p className="flex justify-between text-ink-muted"><span>IVA</span><span className="num">{formatCOP(fromCents(totals.tax))}</span></p>}
          <p className="flex justify-between items-baseline pt-1"><span className="text-ink font-medium">Total</span>
            <span className="text-2xl font-semibold text-ink num">{formatCOP(fromCents(totals.total))}</span></p>
        </div>
        {tab && tabActions ? (
          <>
            <div className="grid grid-cols-2 gap-2">
              <Button size="lg" variant="outline" className="h-14 px-2 text-sm leading-tight" loading={tabActions.saving}
                      disabled={lines.some((l) => !(Number(l.quantity) > 0))} onClick={tabActions.onSave}>
                Guardar en la mesa
              </Button>
              <Button size="lg" className="h-14 text-lg" disabled={!lines.length || lines.some((l) => !(Number(l.quantity) > 0)) || tabActions.saving}
                      onClick={onCharge}>
                Cobrar
              </Button>
            </div>
            <div className="flex items-center justify-between gap-2 text-sm">
              <button type="button" onClick={tabActions.onBack} className="inline-flex items-center gap-1 text-ink-muted hover:text-ink">
                <ArrowLeft size={14} /> {dirty ? 'Volver sin guardar' : 'Volver a mesas'}
              </button>
              <button type="button" onClick={tabActions.onPreBill} disabled={!lines.length}
                      className="inline-flex items-center gap-1 text-ink-muted hover:text-ink disabled:opacity-50">
                <Printer size={14} /> Precuenta
              </button>
              <button type="button" onClick={tabActions.onCancel} className="text-ink-muted hover:text-danger">Cancelar cuenta</button>
            </div>
          </>
        ) : (
          <>
            <Button size="lg" fullWidth className="h-14 text-lg" disabled={!lines.length || lines.some((l) => !(Number(l.quantity) > 0))}
                    onClick={onCharge}>
              Cobrar{count > 0 && ` · ${count} ${count === 1 ? 'producto' : 'productos'}`}
            </Button>
            {lines.length > 0 && (
              <button type="button" onClick={clear} className="w-full text-sm text-ink-muted hover:text-danger">Vaciar venta</button>
            )}
          </>
        )}
      </div>
    </div>
  )
}

function SaleDone({ sale, onNext }: { sale: Sale; onNext: () => void }) {
  const saleAction = useDisplayStore((st) => st.saleAction)
  const printed = useRef(false)
  useEffect(() => {
    // Al cobrar: ticket completo (que abre el cajón) o solo una línea que abre el cajón.
    // Una sola vez, aunque el efecto se repita.
    if (saleAction === 'manual' || printed.current) return
    if (saleAction === 'drawer') {
      // El cajón ya se pidió al confirmar; aquí solo el respaldo si el conector no lo abrió
      printed.current = true
      void finishSaleDrawer(`${sale.number} · ${formatTime(sale.created_at)} · ${formatCOP(sale.total)}`)
      return
    }
    const timer = window.setTimeout(() => {  // deja pintar el ticket antes de imprimir
      printed.current = true
      window.print()
    }, 300)
    return () => window.clearTimeout(timer)
  }, [saleAction, sale])
  return (
    <Modal title="Venta registrada" isOpen onClose={onNext} size="lg">
      {/* Dos columnas: el cambio y los botones a la izquierda; el ticket completo, sin desplazarse, a la derecha */}
      <div className="grid gap-6 sm:grid-cols-[minmax(0,1fr)_auto] items-start">
        <div className="space-y-5 sm:pt-4">
          <div className="text-center space-y-1">
            <CheckCircle2 size={40} className="mx-auto text-success" />
            <p className="text-sm text-ink-muted">{sale.number} · {formatDateTime(sale.created_at)}</p>
            {Number(sale.change_given) > 0 ? (
              <>
                <p className="text-sm text-ink-muted pt-3">Cambio a entregar</p>
                <p className="text-5xl font-semibold text-ink num">{formatCOP(sale.change_given)}</p>
                <p className="text-sm text-ink-muted pt-1">Total {formatCOP(sale.total)}</p>
              </>
            ) : (
              <>
                <p className="text-sm text-ink-muted pt-3">Total cobrado</p>
                <p className="text-4xl font-semibold text-ink num">{formatCOP(sale.total)}</p>
              </>
            )}
          </div>
          <div className="space-y-2.5">
            <Button size="lg" fullWidth autoFocus onClick={onNext} className="h-14 text-lg">Nueva venta</Button>
            <Button variant="outline" size="lg" fullWidth icon={<Printer size={16} />} onClick={() => window.print()}>Imprimir ticket</Button>
          </div>
        </div>
        <div className="rounded-xl border border-line bg-white justify-self-center"><Receipt sale={sale} /></div>
        <PrintableReceipt sale={sale} />
      </div>
    </Modal>
  )
}

/** Precuenta de la mesa para la impresora térmica: lo que se lleva hasta ahora, sin cobrar. */
function PreBill({ name, lines }: { name: string; lines: ReturnType<typeof useCartStore.getState>['lines'] }) {
  const totals = cartTotals(lines)
  const row = 'flex justify-between gap-2'
  return createPortal(
    <div className="print-only">
      <div className="print-ticket font-mono text-[12px] leading-snug text-black bg-white">
        <p className="text-center font-bold text-[14px]">PRECUENTA</p>
        <p className="text-center font-bold">{name}</p>
        <p className="text-center">{formatDateTime(new Date().toISOString())}</p>
        <div className="my-1.5 border-t border-dashed border-black" />
        {lines.map((l) => (
          <div key={l.itemId}>
            <p>{l.name}</p>
            <p className={row}><span>{formatQty(l.quantity, l.unitSymbol)} × {formatCOP(fromCents(lineTotals(l).total / Number(l.quantity)))}</span>
              <span>{formatCOP(fromCents(lineTotals(l).total))}</span></p>
          </div>
        ))}
        <div className="my-1.5 border-t border-dashed border-black" />
        {totals.tax > 0 && <p className={row}><span>Impuestos incluidos</span><span>{formatCOP(fromCents(totals.tax))}</span></p>}
        <p className={cn(row, 'font-bold text-[14px]')}><span>TOTAL</span><span>{formatCOP(fromCents(totals.total))}</span></p>
        <p className="text-center text-[10px] mt-2">Precuenta: no es comprobante de pago.</p>
      </div>
    </div>,
    document.body,
  )
}

function CancelTabModal({ tabName, hasItems, onClose, onConfirm, pending, error }: {
  tabName: string; hasItems: boolean; onClose: () => void; onConfirm: (reason: string) => void; pending: boolean; error: unknown
}) {
  const [reason, setReason] = useState('')
  return (
    <Modal title={`Cancelar la cuenta de ${tabName}`} isOpen onClose={onClose} size="sm">
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); onConfirm(reason) }}>
        <p className="text-sm text-ink-muted">
          {hasItems ? 'La cuenta tiene productos y no se cobrarán. Queda registrado quién la canceló y por qué.'
                    : 'La mesa queda libre.'}
        </p>
        {hasItems && <Input label="Motivo" required autoFocus maxLength={200} placeholder="Ej.: se abrió la mesa equivocada"
                            value={reason} onChange={(e) => setReason(e.target.value)} />}
        {error != null && <Alert tone="danger">{getErrorMessage(error)}</Alert>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Volver</Button>
          <Button type="submit" variant="danger" loading={pending} disabled={hasItems && !reason.trim()}>Cancelar cuenta</Button>
        </div>
      </form>
    </Modal>
  )
}

export default function PosPage() {
  const queryClient = useQueryClient()
  const can = useCan()
  const hasTables = useHasModule()('tables')
  const session = useQuery({ queryKey: ['cash-current'], queryFn: cashApi.current })
  const methods = useQuery({ queryKey: ['payment-methods'], queryFn: salesApi.paymentMethods, staleTime: 300_000 })
  const { lines, customer, add, clear, tab, loadTab } = useCartStore()
  const [charging, setCharging] = useState(false)
  const [done, setDone] = useState<Sale | null>(null)
  const [mode, setMode] = useState<'tables' | 'quick'>('tables')
  const [cancelling, setCancelling] = useState(false)

  const refreshTables = () => void queryClient.invalidateQueries({ queryKey: ['tables'] })
  const tabPayload = () => useCartStore.getState().lines.map((l) => ({ item: l.itemId, quantity: l.quantity }))

  // Si otra persona cambió la cuenta, se recarga la versión guardada y se avisa
  const onTabError = async (error: unknown) => {
    toast.error(getErrorMessage(error))
    const current = useCartStore.getState().tab
    if (current) {
      try { loadTab(await tablesApi.get(current.id)) } catch { clear() }
    }
  }
  const saveTab = useMutation({
    mutationFn: () => {
      const t = useCartStore.getState().tab!
      return tablesApi.setLines(t.id, t.version, tabPayload())
    },
    onError: onTabError,
  })
  const cancelTab = useMutation({
    mutationFn: (reason: string) => tablesApi.cancel(useCartStore.getState().tab!.id, reason),
    onSuccess: (closed) => { toast.success(`Cuenta de ${closed.name} cancelada`); setCancelling(false); clear(); refreshTables() },
  })

  const openTab = (opened: OpenTab) => {
    if (!tab && useCartStore.getState().lines.length
        && !window.confirm('Hay una venta rápida sin cobrar. Si abres la mesa, se descarta. ¿Continuar?')) return
    loadTab(opened)
  }
  const saveAndBack = async () => {
    const saved = await saveTab.mutateAsync().catch(() => null)
    if (!saved) return
    toast.success(`Guardado en ${saved.name}`)
    clear()
    refreshTables()
  }
  const chargeTab = async () => {
    const state = useCartStore.getState()
    if (state.tab && linesKey(state.lines) !== state.savedKey) {   // primero se guarda lo último que se agregó
      const saved = await saveTab.mutateAsync().catch(() => null)
      if (!saved) return
      loadTab(saved)
    }
    setCharging(true)
  }

  if (session.isLoading) return <div className="p-8"><Skeleton height={400} /></div>
  if (!session.data) return <div className="px-4"><OpenSessionCard /></div>

  const s = session.data
  const showBoard = hasTables && mode === 'tables' && !tab
  const modeButton = (value: 'tables' | 'quick', label: string, Icon: typeof Armchair) => (
    <button type="button" role="tab" aria-selected={mode === value} onClick={() => setMode(value)}
            className={cn('h-10 px-4 rounded-lg text-sm font-medium inline-flex items-center gap-1.5 transition-colors',
              mode === value ? 'bg-surface text-ink shadow-sm' : 'text-ink-muted hover:text-ink')}>
      <Icon size={15} />{label}
    </button>
  )
  return (
    <div className="h-[calc(100dvh-3.5rem)] xl:h-dvh p-3 md:p-5 flex flex-col gap-3">
      {hasTables && !tab && (
        <div role="tablist" aria-label="Forma de vender" className="self-start inline-flex gap-1 rounded-xl bg-surface-muted p-1">
          {modeButton('tables', 'Mesas', Armchair)}
          {modeButton('quick', 'Venta rápida', Zap)}
        </div>
      )}
      {showBoard ? (
        <div className="flex-1 min-h-0"><TablesBoard onOpen={openTab} /></div>
      ) : (
        <div className="flex-1 min-h-0 grid gap-4 grid-cols-[minmax(0,1fr)] lg:grid-cols-[minmax(0,1fr)_380px] grid-rows-[minmax(0,1fr)_minmax(0,1fr)] lg:grid-rows-1">
          <ProductGrid onAdd={(item) => add(item)} />
          <Cart sessionLabel={`${s.register_name} · ${s.opened_by_name}`}
                onCharge={() => (tab ? void chargeTab() : setCharging(true))}
                tabActions={tab ? {
                  onSave: () => void saveAndBack(),
                  onBack: () => { clear(); refreshTables() },
                  onPreBill: () => window.print(),
                  onCancel: () => setCancelling(true),
                  saving: saveTab.isPending,
                } : undefined} />
        </div>
      )}
      {saveTab.isError && tab && <Alert tone="danger">{getErrorMessage(saveTab.error)}</Alert>}
      {tab && !charging && !done && <PreBill name={tab.name} lines={lines} />}
      {charging && methods.data && (
        <PaymentModal lines={lines} customerId={customer?.id ?? null} methods={methods.data}
                      canDiscount={can('sales.discount')} onClose={() => setCharging(false)}
                      title={tab ? `Cobrar · ${tab.name}` : undefined}
                      submit={tab ? (payload) => tablesApi.charge(tab.id, {
                        client_uuid: payload.client_uuid, customer: payload.customer, discount: payload.discount,
                        payments: payload.payments,
                      }) : undefined}
                      onPaid={(sale) => {
                        setCharging(false); setDone(sale); clear()
                        // El sonido acompaña al cajón: en "solo abrir cajón" ya sonó al confirmar
                        const display = useDisplayStore.getState()
                        if (display.coinSound && display.saleAction !== 'drawer') playCoins()
                        void queryClient.invalidateQueries({ queryKey: ['pos-catalog'] })
                        void queryClient.invalidateQueries({ queryKey: ['cash-current'] })
                        void queryClient.invalidateQueries({ queryKey: ['sales'] })
                        void queryClient.invalidateQueries({ queryKey: ['sales-today'] })
                        refreshTables()
                      }} />
      )}
      {cancelling && tab && (
        <CancelTabModal tabName={tab.name} hasItems={useCartStore.getState().savedKey !== ''}
                        onClose={() => setCancelling(false)} onConfirm={(reason) => cancelTab.mutate(reason)}
                        pending={cancelTab.isPending} error={cancelTab.error} />
      )}
      {done && <SaleDone sale={done} onNext={() => setDone(null)} />}
    </div>
  )
}
