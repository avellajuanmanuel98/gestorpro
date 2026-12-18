"""Aislamiento de mesas y cuentas abiertas: nada de otra empresa se ve, se usa ni se cobra."""
import uuid

import pytest

from gestorpro.capabilities.tables.models import OpenTab
from gestorpro.core.cash.models import CashRegister
from gestorpro.core.sales.models import PaymentMethod
from gestorpro.core.tenancy.context import tenant_context
from tests import support as s

pytestmark = [pytest.mark.isolation, pytest.mark.django_db]
TABLES, TABS = '/api/tables/', '/api/tables/tabs/'


@pytest.fixture
def two():
    a, b = s.make_tenant('Bar A', modules=('tables',)), s.make_tenant('Bar B', modules=('tables',))
    api_a = s.api_for(s.make_user(a, 'sup@bara.co', 'SUPERVISOR'))
    api_b = s.api_for(s.make_user(b, 'sup@barb.co', 'SUPERVISOR'))
    item_a, item_b = s.make_product(a, code='A-1'), s.make_product(b, code='B-1')
    table_b = api_b.post(TABLES, {'count': 2}, format='json').data['tables'][0]
    api_a.post(TABLES, {'count': 2}, format='json')
    tab_b = api_b.post(TABS, {'table': table_b['id']}, format='json').data
    tab_b = api_b.put(f"{TABS}{tab_b['id']}/lines/", {'version': 1, 'lines': [{'item': item_b.id, 'quantity': '1'}]},
                      format='json').data
    return locals()


def test_tables_and_tabs_of_another_company_are_invisible(two):
    grid = two['api_a'].get(TABLES).data
    assert two['table_b']['id'] not in {t['id'] for t in grid['tables']}
    assert all(t['tab'] is None for t in grid['tables']) and grid['named_tabs'] == []
    assert two['api_a'].get(f"{TABS}{two['tab_b']['id']}/").status_code == 404


def test_cannot_open_edit_charge_or_cancel_a_tab_of_another_company(two):
    api, tab_b = two['api_a'], two['tab_b']
    assert api.post(TABS, {'table': two['table_b']['id']}, format='json').status_code == 400
    body = {'version': tab_b['version'], 'lines': [{'item': two['item_a'].id, 'quantity': '5'}]}
    assert api.put(f"{TABS}{tab_b['id']}/lines/", body, format='json').status_code == 404
    with tenant_context(two['a']):
        reg, cash = CashRegister.objects.get(), PaymentMethod.objects.get(code='cash')
    api.post('/api/cash/sessions/', {'register': reg.id, 'opening_amount': '0'}, format='json')
    pay = {'client_uuid': str(uuid.uuid4()), 'payments': [{'method': cash.id, 'amount': '1000'}]}
    assert api.post(f"{TABS}{tab_b['id']}/charge/", pay, format='json').status_code == 404
    assert api.post(f"{TABS}{tab_b['id']}/cancel/", {'reason': 'x'}, format='json').status_code == 404
    with tenant_context(two['b']):
        untouched = OpenTab.objects.get(pk=tab_b['id'])
        assert untouched.status == 'open' and untouched.version == tab_b['version']
        assert [line.item_id for line in untouched.lines.all()] == [two['item_b'].id]


def test_cannot_put_products_of_another_company_in_my_tab(two):
    api = two['api_a']
    tab = api.post(TABS, {'name': 'Barra'}, format='json').data
    res = api.put(f"{TABS}{tab['id']}/lines/", {'version': tab['version'],
                                               'lines': [{'item': two['item_b'].id, 'quantity': '1'}]}, format='json')
    assert res.status_code == 400 and 'no existe' in str(res.data)
