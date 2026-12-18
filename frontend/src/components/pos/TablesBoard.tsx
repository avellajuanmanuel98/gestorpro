import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Armchair, Clock, Plus, Users } from 'lucide-react'
import { tablesApi, type OpenTab } from '@/api/tables'
import Alert from '@/components/ui/Alert'
import Button from '@/components/ui/Button'
import EmptyState from '@/components/ui/EmptyState'
import Input from '@/components/ui/Input'
import Modal from '@/components/ui/Modal'
import { Skeleton } from '@/components/ui/Skeleton'
import { cn } from '@/lib/cn'
import { formatTime } from '@/lib/dates'
import { getErrorMessage } from '@/lib/errors'
import { formatCOP } from '@/lib/money'
import { cartTotals, fromCents } from '@/lib/pos'
import { useCan } from '@/store/authStore'
import { tabToLines } from '@/store/cartStore'

const tabTotal = (tab: OpenTab) => cartTotals(tabToLines(tab)).total
const tabCount = (tab: OpenTab) => tab.lines.reduce((n, l) => n + Number(l.quantity), 0)

/** Cuadrícula de mesas: libres u ocupadas (con su total y hora), más las cuentas con nombre. */
export default function TablesBoard({ onOpen }: { onOpen: (tab: OpenTab) => void }) {
  const queryClient = useQueryClient()
  const canManage = useCan()('tables.manage')
  const board = useQuery({ queryKey: ['tables'], queryFn: tablesApi.board, refetchInterval: 15_000 })
  const [naming, setNaming] = useState(false)
  const [name, setName] = useState('')
  const [count, setCount] = useState('6')

  const open = useMutation({
    mutationFn: tablesApi.open,
    onSuccess: (tab) => { setNaming(false); setName(''); onOpen(tab) },
  })
  const create = useMutation({
    mutationFn: (n: number) => tablesApi.createTables(n),
    onSuccess: (data) => queryClient.setQueryData(['tables'], data),
  })

  if (board.isLoading) return <Skeleton height={320} />
  const data = board.data
  if (!data) return <Alert tone="danger">{getErrorMessage(board.error)}</Alert>

  if (!data.tables.length) {
    return (
      <div className="h-full flex items-center justify-center">
        <div className="max-w-sm w-full rounded-2xl border border-line bg-surface p-6 space-y-4">
          <EmptyState compact icon={<Armchair size={20} />} title="Aún no hay mesas"
                      description={canManage ? '¿Cuántas mesas tiene el local? Se crean numeradas: Mesa 1, Mesa 2…'
                                             : 'Pídele a la dueña o a un supervisor que las cree.'} />
          {canManage && (
            <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); create.mutate(Number(count)) }}>
              <div className="flex-1"><Input label="Número de mesas" inputMode="numeric" value={count}
                                             onChange={(e) => setCount(e.target.value.replace(/\D/g, ''))} /></div>
              <Button type="submit" loading={create.isPending} disabled={!(Number(count) > 0)}>Crear mesas</Button>
            </form>
          )}
          {create.isError && <Alert tone="danger">{getErrorMessage(create.error)}</Alert>}
        </div>
      </div>
    )
  }

  const card = 'rounded-2xl border p-4 text-left transition-colors min-h-28 flex flex-col justify-between'
  return (
    <div className="h-full min-h-0 overflow-y-auto space-y-5">
      {open.isError && <Alert tone="danger">{getErrorMessage(open.error)}</Alert>}
      <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-4 gap-3">
        {data.tables.map((t) => {
          const busy = t.tab !== null
          return (
            <button key={t.id} type="button" disabled={open.isPending}
                    onClick={() => (t.tab ? onOpen(t.tab) : open.mutate({ table: t.id }))}
                    aria-label={busy ? `${t.name}, ocupada, ${formatCOP(fromCents(tabTotal(t.tab!)))}` : `${t.name}, libre`}
                    className={cn(card, busy ? 'border-primary bg-primary-soft hover:opacity-90'
                                             : 'border-line bg-surface hover:bg-surface-muted')}>
              <span className="flex items-center justify-between gap-2">
                <span className={cn('text-lg font-semibold', busy ? 'text-primary-ink' : 'text-ink')}>{t.name}</span>
                <span className={cn('text-xs font-medium px-2 py-0.5 rounded-full',
                  busy ? 'bg-primary text-white' : 'bg-success-soft text-success')}>{busy ? 'Ocupada' : 'Libre'}</span>
              </span>
              {busy ? (
                <span className="space-y-0.5">
                  <span className="block text-2xl font-semibold text-ink num">{formatCOP(fromCents(tabTotal(t.tab!)))}</span>
                  <span className="flex items-center gap-1 text-xs text-ink-muted">
                    <Clock size={12} /> {formatTime(t.tab!.opened_at)} · {tabCount(t.tab!)} {tabCount(t.tab!) === 1 ? 'producto' : 'productos'}
                  </span>
                </span>
              ) : <span className="text-sm text-ink-muted">Toca para abrir la cuenta</span>}
            </button>
          )
        })}
      </div>

      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <p className="text-sm font-medium text-ink">Cuentas con nombre <span className="text-ink-muted font-normal">(barra, para llevar…)</span></p>
          <Button size="sm" variant="outline" icon={<Plus size={14} />} onClick={() => setNaming(true)}>Cuenta con nombre</Button>
        </div>
        {data.named_tabs.length > 0 && (
          <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-4 gap-3">
            {data.named_tabs.map((tab) => (
              <button key={tab.id} type="button" onClick={() => onOpen(tab)}
                      className={cn(card, 'border-primary bg-primary-soft hover:opacity-90')}>
                <span className="flex items-center gap-1.5 text-base font-semibold text-primary-ink truncate"><Users size={15} />{tab.name}</span>
                <span className="block text-xl font-semibold text-ink num">{formatCOP(fromCents(tabTotal(tab)))}</span>
                <span className="text-xs text-ink-muted">{formatTime(tab.opened_at)}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      <Modal title="Cuenta con nombre" subtitle="Para la barra o un pedido sin mesa." isOpen={naming} onClose={() => setNaming(false)} size="sm">
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); open.mutate({ name }) }}>
          <Input label="Nombre" autoFocus required maxLength={60} placeholder="Ej.: Barra – Carlos" value={name}
                 onChange={(e) => setName(e.target.value)} />
          {open.isError && <Alert tone="danger">{getErrorMessage(open.error)}</Alert>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setNaming(false)}>Cancelar</Button>
            <Button type="submit" loading={open.isPending} disabled={!name.trim()}>Abrir cuenta</Button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
