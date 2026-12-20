"""
Reglas de las cuentas de mesa.

- Una mesa tiene a lo sumo una cuenta abierta; abrir una mesa ocupada devuelve su cuenta.
- La cuenta guarda productos y cantidades. Los precios los pone el servidor al cobrar.
- Cambiar los productos exige la versión vigente: si dos personas editan la misma mesa a la vez,
  la segunda recibe un aviso en lugar de borrar sin saberlo lo que agregó la primera.
- Cobrar convierte la cuenta en una venta normal (sales.complete_sale) en la misma transacción:
  o queda cobrada y con su venta, o no pasa nada. Reintentar el cobro no duplica la venta.
- Quitar productos o cancelar queda en la auditoría; cancelar una cuenta con productos
  exige el permiso de administrar mesas.
"""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from gestorpro.core.audit import services as audit
from gestorpro.core.catalog.models import Item
from gestorpro.core.sales import services as sales
from gestorpro.kernel.money import money_str

from .models import DiningTable, OpenTab, TabLine

MAX_TABLES = 200


class TabChanged(ValidationError):
    """La cuenta cambió desde que se abrió en esta pantalla (otra persona la editó)."""
    status_code = 409
    default_detail = 'Otra persona cambió esta cuenta. Ábrela de nuevo para ver lo último.'


def create_tables(count: int) -> list[DiningTable]:
    """Agrega `count` mesas, numeradas a continuación de las que ya hay (Mesa 1, Mesa 2…)."""
    if count < 1 or count > 50:
        raise ValidationError({'count': 'Indica entre 1 y 50 mesas.'})
    existing = DiningTable.objects.count()
    if existing + count > MAX_TABLES:
        raise ValidationError({'count': f'Máximo {MAX_TABLES} mesas.'})
    names = set(DiningTable.objects.values_list('name', flat=True))
    created, n = [], existing
    while len(created) < count:
        n += 1
        name = f'Mesa {n}'
        if name in names:
            continue
        created.append(DiningTable.objects.create(name=name, sort=n))
    audit.record('tables.tables.created', summary=f'Agregó {count} mesa(s)')
    return created


@transaction.atomic
def open_tab(*, user, table: DiningTable | None = None, name: str = '') -> tuple[OpenTab, bool]:
    """Abre la cuenta de una mesa (o una cuenta con nombre). Devuelve (cuenta, creada)."""
    if table is not None:
        table = DiningTable.objects.select_for_update().get(pk=table.pk)
        if not table.is_active:
            raise ValidationError({'table': 'Esa mesa no está disponible.'})
        current = OpenTab.objects.filter(table=table, status=OpenTab.Status.OPEN).first()
        if current:
            return current, False
        tab = OpenTab.objects.create(table=table, name=table.name, opened_by=user)
    else:
        name = (name or '').strip()
        if not name:
            raise ValidationError({'name': 'Escribe un nombre para la cuenta (ej.: Barra – Carlos).'})
        tab = OpenTab.objects.create(name=name[:60], opened_by=user)
    audit.record('tables.tab.opened', target=tab, summary=f'Abrió la cuenta «{tab.name}»')
    return tab, True


def _locked_open(tab_id: int) -> OpenTab:
    tab = OpenTab.objects.select_for_update().filter(pk=tab_id).first()
    if tab is None:
        raise NotFound('La cuenta no existe.')
    if not tab.is_open:
        raise ValidationError(f'La cuenta «{tab.name}» ya está {tab.get_status_display().lower()}.')
    return tab


@transaction.atomic
def set_lines(*, user, tab_id: int, version: int, lines: list[dict]) -> OpenTab:
    """Reemplaza los productos de la cuenta por `lines` ([{item, quantity}])."""
    tab = _locked_open(tab_id)
    if version != tab.version:
        raise TabChanged()

    grouped: dict[int, Decimal] = {}
    for raw in lines:
        qty = Decimal(str(raw['quantity']))
        if qty <= 0:
            raise ValidationError({'lines': 'Las cantidades deben ser mayores que cero.'})
        grouped[raw['item']] = grouped.get(raw['item'], Decimal('0')) + qty
    items = Item.objects.select_related('unit').in_bulk(list(grouped))
    for item_id, qty in grouped.items():
        item = items.get(item_id)
        if item is None:
            raise ValidationError({'lines': 'Uno de los productos no existe.'})
        if not item.is_active or not item.is_sellable:
            raise ValidationError({'lines': f'«{item.name}» no está disponible para la venta.'})
        if item.price <= 0:
            raise ValidationError({'lines': f'«{item.name}» no tiene precio. Pónselo en Inventario → Productos.'})
        if item.unit.code == 'und' and qty != qty.to_integral_value():
            raise ValidationError({'lines': f'«{item.name}» se vende por unidades enteras.'})

    before = {line.item_id: line.quantity for line in tab.lines.select_related('item')}
    removed = [(item_id, qty - grouped.get(item_id, Decimal('0'))) for item_id, qty in before.items()
               if grouped.get(item_id, Decimal('0')) < qty]
    tab.lines.all().delete()
    TabLine.objects.bulk_create([TabLine(tab=tab, item_id=item_id, quantity=qty) for item_id, qty in grouped.items()])
    tab.version += 1
    tab.save(update_fields=['version', 'updated_at'])
    if removed:
        names = Item.objects.in_bulk([i for i, _ in removed])
        detail = ', '.join(f'{_qty(q)} {names[i].name}' for i, q in removed if i in names)
        audit.record('tables.tab.items_removed', target=tab, summary=f'Quitó de «{tab.name}»: {detail}')
    return tab


@transaction.atomic
def cancel_tab(*, membership, tab_id: int, reason: str) -> OpenTab:
    tab = _locked_open(tab_id)
    has_items = tab.lines.exists()
    if has_items and not membership.has_perm('tables.manage'):
        raise PermissionDenied('La cuenta tiene productos: solo la dueña o un supervisor puede cancelarla.')
    reason = (reason or '').strip()
    if has_items and not reason:
        raise ValidationError({'reason': 'Explica por qué se cancela una cuenta con productos.'})
    tab.status = OpenTab.Status.CANCELLED
    tab.cancel_reason = reason[:200]
    tab.closed_at, tab.closed_by = timezone.now(), membership.user
    tab.save(update_fields=['status', 'cancel_reason', 'closed_at', 'closed_by', 'updated_at'])
    audit.record('tables.tab.cancelled', target=tab,
                 summary=f'Canceló la cuenta «{tab.name}»' + (f': {reason}' if reason else ''))
    return tab


@transaction.atomic
def charge_tab(*, membership, tab_id: int, client_uuid, payments: list[dict], customer=None, discount=None):
    """Cobra la cuenta: crea la venta normal y deja la cuenta cobrada. Devuelve (venta, creada)."""
    if not membership.has_perm('sales.sell'):
        raise PermissionDenied('No tienes permiso para cobrar.')
    tab = OpenTab.objects.select_for_update().filter(pk=tab_id).first()
    if tab is None:
        raise NotFound('La cuenta no existe.')
    # Reintento del mismo cobro (doble clic, mala señal): devuelve la venta ya hecha
    if tab.status == OpenTab.Status.PAID and tab.sale and tab.sale.client_uuid == client_uuid:
        return tab.sale, False
    if not tab.is_open:
        raise ValidationError(f'La cuenta «{tab.name}» ya está {tab.get_status_display().lower()}.')
    lines = [{'item': line.item_id, 'quantity': line.quantity} for line in tab.lines.all()]
    if not lines:
        raise ValidationError({'lines': 'La cuenta no tiene productos.'})
    sale, created = sales.complete_sale(membership=membership, client_uuid=client_uuid, lines=lines,
                                        payments=payments, customer=customer, discount=discount)
    tab.status = OpenTab.Status.PAID
    tab.sale = sale
    tab.closed_at, tab.closed_by = timezone.now(), membership.user
    tab.save(update_fields=['status', 'sale', 'closed_at', 'closed_by', 'updated_at'])
    audit.record('tables.tab.paid', target=tab,
                 summary=f'Cobró la cuenta «{tab.name}» con la venta {sale.number} (${money_str(sale.total)})')
    return sale, created


def _qty(q: Decimal) -> str:
    return format(q.normalize(), 'f')
