"""Mesas y cuentas abiertas: la cuenta se llena durante la visita y se cobra al final como una venta normal."""
import uuid
from decimal import Decimal

import pytest

from gestorpro.capabilities.tables.models import DiningTable, OpenTab
from gestorpro.core.audit.models import AuditLog
from gestorpro.core.cash.models import CashMovement, CashRegister
from gestorpro.core.catalog.models import Item, UnitOfMeasure
from gestorpro.core.sales.models import PaymentMethod, Sale
from gestorpro.core.tenancy.context import tenant_context
from tests import support as s

pytestmark = pytest.mark.django_db
TABLES, TABS = '/api/tables/', '/api/tables/tabs/'


def make_item(tenant, name, price, tax='0', unit='und', stock='50'):
    with tenant_context(tenant):
        return Item.objects.create(name=name, code=name[:10].upper(), price=Decimal(price), tax_rate=Decimal(tax),
                                   unit=UnitOfMeasure.objects.get(code=unit), stock=Decimal(stock))


@pytest.fixture
def bar(db):
    t = s.make_tenant('Gastrobar La Esquina', modules=('tables',))
    cashier = s.make_user(t, 'caj@bar.co', 'CASHIER')
    with tenant_context(t):
        register = CashRegister.objects.get()
        cash = PaymentMethod.objects.get(code='cash')
    ctx = {
        't': t, 'register': register, 'cash': cash, 'cashier_user': cashier,
        'cashier': s.api_for(cashier),
        'supervisor': s.api_for(s.make_user(t, 'sup@bar.co', 'SUPERVISOR')),
        'beer': make_item(t, 'Cerveza', '6000'),
        'snack': make_item(t, 'Picada', '25000', tax='8'),
    }
    res = ctx['supervisor'].post(TABLES, {'count': 6}, format='json')
    assert res.status_code == 200, res.content
    ctx['tables'] = res.data['tables']
    return ctx


def open_cash(ctx, api='cashier'):
    res = ctx[api].post('/api/cash/sessions/', {'register': ctx['register'].id, 'opening_amount': '50000'},
                        format='json')
    assert res.status_code == 201, res.content


def open_table(ctx, n=0, api='cashier'):
    return ctx[api].post(TABS, {'table': ctx['tables'][n]['id']}, format='json')


def set_lines(ctx, tab, lines, api='cashier'):
    body = {'version': tab['version'], 'lines': [{'item': i.id, 'quantity': q} for i, q in lines]}
    return ctx[api].put(f"{TABS}{tab['id']}/lines/", body, format='json')


def charge(ctx, tab, amount, api='cashier', client_uuid=None):
    body = {'client_uuid': client_uuid or str(uuid.uuid4()), 'payments': [{'method': ctx['cash'].id, 'amount': amount}]}
    return ctx[api].post(f"{TABS}{tab['id']}/charge/", body, format='json')


def test_tables_are_created_numbered_and_only_by_whoever_manages_them(bar):
    assert [t['name'] for t in bar['tables']] == [f'Mesa {n}' for n in range(1, 7)]
    assert all(t['tab'] is None for t in bar['tables'])
    assert bar['cashier'].post(TABLES, {'count': 2}, format='json').status_code == 403
    more = bar['supervisor'].post(TABLES, {'count': 2}, format='json').data['tables']
    assert [t['name'] for t in more][-2:] == ['Mesa 7', 'Mesa 8']


def test_a_table_has_one_open_tab_and_opening_it_again_returns_the_same(bar):
    first = open_table(bar)
    assert first.status_code == 201 and first.data['name'] == 'Mesa 1' and first.data['status'] == 'open'
    again = open_table(bar, api='supervisor')
    assert again.status_code == 200 and again.data['id'] == first.data['id']
    grid = bar['cashier'].get(TABLES).data
    assert grid['tables'][0]['tab']['id'] == first.data['id'] and grid['tables'][1]['tab'] is None


def test_named_tabs_for_the_bar(bar):
    res = bar['cashier'].post(TABS, {'name': '  Barra – Carlos '}, format='json')
    assert res.status_code == 201 and res.data['name'] == 'Barra – Carlos' and res.data['table'] is None
    assert bar['cashier'].post(TABS, {'name': ' '}, format='json').status_code == 400
    assert [t['name'] for t in bar['cashier'].get(TABLES).data['named_tabs']] == ['Barra – Carlos']


def test_the_tab_fills_up_during_the_visit_and_shows_current_prices(bar):
    tab = open_table(bar).data
    tab = set_lines(bar, tab, [(bar['beer'], '2')]).data
    tab = set_lines(bar, tab, [(bar['beer'], '3'), (bar['snack'], '1')]).data   # otra ronda + picada
    assert tab['version'] == 3
    lines = {line['name']: (line['quantity'], line['price']) for line in tab['lines']}
    assert lines == {'Cerveza': ('3.0000', '6000.00'), 'Picada': ('1.0000', '25000.00')}


def test_two_people_editing_the_same_tab_do_not_overwrite_each_other(bar):
    tab = open_table(bar).data
    set_lines(bar, tab, [(bar['beer'], '2')])                          # mesero 1
    stale = set_lines(bar, tab, [(bar['snack'], '1')], api='supervisor')  # mesero 2, con la versión vieja
    assert stale.status_code == 409
    current = bar['cashier'].get(f"{TABS}{tab['id']}/").data
    assert [line['name'] for line in current['lines']] == ['Cerveza']


def test_invalid_lines_are_rejected(bar):
    tab = open_table(bar).data
    assert set_lines(bar, tab, [(bar['beer'], '1.5')]).status_code == 400   # cerveza por unidades enteras
    assert set_lines(bar, tab, [(bar['beer'], '0')]).status_code == 400
    with tenant_context(bar['t']):
        Item.objects.filter(pk=bar['snack'].pk).update(is_active=False)
    assert set_lines(bar, tab, [(bar['snack'], '1')]).status_code == 400


def test_charging_turns_the_tab_into_a_normal_sale_and_frees_the_table(bar):
    open_cash(bar)
    tab = open_table(bar).data
    tab = set_lines(bar, tab, [(bar['beer'], '3'), (bar['snack'], '1')]).data
    res = charge(bar, tab, '50000')
    # 3 × 6.000 + 25.000 + 8 % de 25.000 (2.000) = 45.000; cambio 5.000
    assert res.status_code == 201, res.content
    assert res.data['total'] == '45000.00' and res.data['change_given'] == '5000.00'
    with tenant_context(bar['t']):
        closed = OpenTab.objects.get(pk=tab['id'])
        sale = Sale.objects.get()
        assert closed.status == 'paid' and closed.sale_id == sale.id and closed.closed_by == bar['cashier_user']
        assert Item.objects.get(pk=bar['beer'].pk).stock == Decimal('47')         # inventario descontado
        assert CashMovement.objects.get(type='sale').amount == Decimal('45000')  # entra a la caja
    assert bar['cashier'].get(TABLES).data['tables'][0]['tab'] is None             # mesa libre
    assert open_table(bar).data['id'] != tab['id']                                   # nueva visita, cuenta nueva


def test_retrying_the_same_charge_does_not_sell_twice(bar):
    open_cash(bar)
    tab = set_lines(bar, open_table(bar).data, [(bar['beer'], '1')]).data
    key = str(uuid.uuid4())
    first, second = charge(bar, tab, '6000', client_uuid=key), charge(bar, tab, '6000', client_uuid=key)
    assert first.status_code == 201 and second.status_code == 200 and first.data['id'] == second.data['id']
    assert charge(bar, tab, '6000').status_code == 400   # otro cobro: la cuenta ya está cobrada
    with tenant_context(bar['t']):
        assert Sale.objects.count() == 1


def test_a_failed_charge_leaves_the_tab_open_and_untouched(bar):
    tab = set_lines(bar, open_table(bar).data, [(bar['beer'], '2')]).data
    res = charge(bar, tab, '12000')   # sin turno de caja abierto
    assert res.status_code == 400 and 'turno de caja' in str(res.data)
    with tenant_context(bar['t']):
        still = OpenTab.objects.get(pk=tab['id'])
        assert still.status == 'open' and still.lines.count() == 1 and Sale.objects.count() == 0
    open_cash(bar)
    assert charge(bar, tab, '10000').status_code == 400   # pago incompleto: tampoco cambia nada
    with tenant_context(bar['t']):
        assert OpenTab.objects.get(pk=tab['id']).status == 'open'
    assert charge(bar, tab, '12000').status_code == 201


def test_an_empty_tab_cannot_be_charged(bar):
    open_cash(bar)
    assert charge(bar, open_table(bar).data, '0').status_code == 400


def test_removing_products_is_audited(bar):
    tab = set_lines(bar, open_table(bar).data, [(bar['beer'], '3')]).data
    set_lines(bar, tab, [(bar['beer'], '1')])
    with tenant_context(bar['t']):
        log = AuditLog.objects.get(action='tables.tab.items_removed')
        assert 'Quitó de «Mesa 1»: 2 Cerveza' in log.summary


def test_cancelling_a_tab_with_products_needs_a_supervisor_and_a_reason(bar):
    empty = open_table(bar, n=1).data
    assert bar['cashier'].post(f"{TABS}{empty['id']}/cancel/", {}, format='json').status_code == 200  # vacía: sí
    tab = set_lines(bar, open_table(bar).data, [(bar['beer'], '2')]).data
    assert bar['cashier'].post(f"{TABS}{tab['id']}/cancel/", {'reason': 'Se fueron'}, format='json').status_code == 403
    assert bar['supervisor'].post(f"{TABS}{tab['id']}/cancel/", {}, format='json').status_code == 400
    res = bar['supervisor'].post(f"{TABS}{tab['id']}/cancel/", {'reason': 'Error de mesa'}, format='json')
    assert res.status_code == 200 and res.data['status'] == 'cancelled'
    assert set_lines(bar, res.data, [(bar['beer'], '1')]).status_code == 400   # cerrada: ya no se edita
    with tenant_context(bar['t']):
        assert Sale.objects.count() == 0


def test_the_module_is_closed_for_businesses_without_tables(bar):
    shop = s.make_tenant('Panadería sin mesas')   # módulos por defecto de los tests: sin 'tables'
    api = s.api_for(s.make_user(shop, 'adm@pan.co', 'ADMIN'))
    for method, url in [('get', TABLES), ('post', TABS)]:
        res = getattr(api, method)(url, {}, format='json')
        assert res.status_code == 403 and res.data['detail'].code == 'module_disabled', url
    with tenant_context(shop):
        assert not DiningTable.objects.exists()


def test_a_product_without_price_cannot_go_on_a_tab(bar):
    free = make_item(bar['t'], 'Michelada', '0')
    tab = open_table(bar).data
    res = set_lines(bar, tab, [(free, '1')])
    assert res.status_code == 400 and 'no tiene precio' in str(res.data)
