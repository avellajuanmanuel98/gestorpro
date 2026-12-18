"""
Gastrobar: la cuenta de la Mesa 3 se llena durante la visita (dos rondas), se imprime la
precuenta y se cobra al final como una venta normal; la mesa queda libre.
"""
import re
from decimal import Decimal

import pytest
from django.db import transaction

from gestorpro.capabilities.tables.models import DiningTable, OpenTab
from gestorpro.core.catalog.models import Item, UnitOfMeasure
from gestorpro.core.sales.models import Sale
from gestorpro.core.tenancy.context import tenant_context
from tests import support as s

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True, serialized_rollback=True)]


@pytest.fixture
def gastrobar():
    t = s.make_tenant('Gastrobar E2E', modules=('tables',))
    s.make_user(t, 'mesero@e2e.co', 'CASHIER')
    with tenant_context(t), transaction.atomic():
        und = UnitOfMeasure.objects.get(code='und')
        Item.objects.create(name='Cerveza', code='CER', price=Decimal('6000'), tax_rate=Decimal('0'), unit=und,
                            stock=Decimal('48'))
        Item.objects.create(name='Picada', code='PIC', price=Decimal('25000'), tax_rate=Decimal('0'), unit=und,
                            stock=Decimal('20'))
        for n in range(1, 7):
            DiningTable.objects.create(name=f'Mesa {n}', sort=n)
    return t


def table_card(page, name):
    return page.get_by_role('button', name=re.compile(f'^{name},'))


def test_a_table_tab_is_filled_in_rounds_and_charged_at_the_end(gastrobar, new_page):
    from playwright.sync_api import expect

    page = new_page()
    page.add_init_script('window.__prints = 0; window.print = () => { window.__prints++ }')
    page.goto('/login')
    page.get_by_label('Email').fill('mesero@e2e.co')
    page.get_by_label('Contraseña').first.fill(s.PASSWORD)
    page.get_by_role('button', name='Entrar').click()
    page.wait_for_url('**/pos')
    page.get_by_label('Base inicial en efectivo').fill('50000')
    page.get_by_role('button', name='Abrir caja').click()

    # Mesas: las 6 libres
    expect(table_card(page, 'Mesa 3')).to_have_accessible_name('Mesa 3, libre')

    # 1ª ronda: 2 cervezas en la Mesa 3
    table_card(page, 'Mesa 3').click()
    expect(page.get_by_role('heading', name='Mesa 3')).to_be_visible()
    for _ in range(2):
        page.get_by_role('button', name=re.compile('^Cerveza')).first.click()
    page.get_by_role('button', name='Guardar en la mesa').click()
    expect(table_card(page, 'Mesa 3')).to_have_accessible_name(re.compile(r'Mesa 3, ocupada, \$\s12\.000'))

    # 2ª ronda: una picada
    table_card(page, 'Mesa 3').click()
    page.get_by_role('button', name=re.compile('^Picada')).first.click()
    page.get_by_role('button', name='Guardar en la mesa').click()
    expect(table_card(page, 'Mesa 3')).to_have_accessible_name(re.compile(r'Mesa 3, ocupada, \$\s37\.000'))

    # "La cuenta, por favor": precuenta y cobro
    table_card(page, 'Mesa 3').click()
    page.get_by_role('button', name='Precuenta').click()
    assert page.evaluate('window.__prints') == 1
    page.get_by_role('button', name='Cobrar', exact=True).click()
    pay = page.get_by_role('dialog', name='Cobrar · Mesa 3')
    pay.get_by_role('button', name='Sumar billete de $ 50.000').click()
    expect(pay.get_by_text('Cambio a entregar')).to_be_visible()
    pay.get_by_role('button', name='Confirmar pago').click()
    page.get_by_role('dialog', name='Venta registrada').get_by_role('button', name='Nueva venta').click()

    # La mesa queda libre y la cuenta, convertida en una venta normal
    expect(table_card(page, 'Mesa 3')).to_have_accessible_name('Mesa 3, libre')
    with tenant_context(gastrobar):
        sale = Sale.objects.get()
        assert sale.total == Decimal('37000') and sale.change_given == Decimal('13000')
        tab = OpenTab.objects.get()
        assert tab.status == 'paid' and tab.sale_id == sale.id
        assert Item.objects.get(code='CER').stock == Decimal('46')
