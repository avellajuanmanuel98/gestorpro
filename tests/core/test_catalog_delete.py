"""Eliminar productos: se borran si no tienen historial; si ya se vendieron se archivan sin tocar el pasado."""
import uuid
from decimal import Decimal

import pytest
from django.db import transaction

from gestorpro.core.audit.models import AuditLog
from gestorpro.core.catalog import services as catalog
from gestorpro.core.catalog.models import Item, UnitOfMeasure
from gestorpro.core.inventory import services as inventory
from gestorpro.core.inventory.models import StockMovement
from gestorpro.core.sales.models import Sale
from gestorpro.core.tenancy.context import tenant_context
from tests import support as s
from tests.core.test_tables import bar, open_cash, open_table, set_lines  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db
ITEMS = s.ENDPOINTS['products']


@pytest.fixture
def shop(bar):  # noqa: F811
    bar['owner'] = s.api_for(s.make_user(bar['t'], 'dueno@bar.co', 'ADMIN'))
    return bar


def item(tenant, name, kind=Item.Kind.RESALE, price='6000'):
    with tenant_context(tenant):
        return Item.objects.create(name=name, code=name[:10].upper(), kind=kind, price=Decimal(price),
                                   tax_rate=Decimal('0'), is_sellable=kind != Item.Kind.RAW_MATERIAL,
                                   unit=UnitOfMeasure.objects.get(code='und'))


def sell(ctx, it, amount='6000'):
    body = {'client_uuid': str(uuid.uuid4()), 'lines': [{'item': it.id, 'quantity': '1'}],
            'payments': [{'method': ctx['cash'].id, 'amount': amount}]}
    return ctx['owner'].post('/api/sales/', body, format='json')


def listed(api, **params):
    return [i['id'] for i in s.results(api.get(ITEMS, {'group': 'products', **params}))]


def test_a_product_never_used_is_really_deleted(shop):
    unused = item(shop['t'], 'Gaseosa')
    assert shop['owner'].delete(f'{ITEMS}{unused.id}/').status_code == 204
    with tenant_context(shop['t']):
        assert not Item.objects.filter(id=unused.id).exists()
        assert AuditLog.objects.filter(action='catalog.item.deleted', entity_id=str(unused.id)).exists()


def test_a_product_with_only_its_opening_stock_is_really_deleted(shop):
    res = shop['owner'].post(ITEMS, {'name': 'Aguila', 'kind': 'resale', 'unit': 'und', 'price': '5000',
                                         'tax_rate': '0', 'stock': '24'}, format='json')
    assert res.status_code == 201, res.content
    pk = res.data['id']
    with tenant_context(shop['t']):
        assert StockMovement.objects.filter(item_id=pk, type=StockMovement.Type.OPENING).exists()
    assert shop['owner'].delete(f'{ITEMS}{pk}/').status_code == 204
    with tenant_context(shop['t']):
        assert not Item.objects.filter(id=pk).exists() and not StockMovement.objects.filter(item_id=pk).exists()


def test_a_sold_product_is_archived_and_the_past_stays_intact(shop):
    beer = shop['beer']
    open_cash(shop, 'owner')
    sale = sell(shop, beer)
    assert sale.status_code == 201, sale.content
    with tenant_context(shop['t']):
        count_before = catalog.products_count()

    res = shop['owner'].delete(f'{ITEMS}{beer.id}/')
    assert res.status_code == 200 and res.data == {'archived': True}

    api = shop['owner']
    assert beer.id not in listed(api) and beer.id not in listed(api, is_active='false')
    assert api.get(f'{ITEMS}{beer.id}/').status_code == 404
    assert beer.id not in [i['id'] for i in api.get('/api/sales/catalog/').data['items']]
    assert sell(shop, beer).status_code == 400  # ya no se vende
    with tenant_context(shop['t']):
        beer.refresh_from_db()
        assert not beer.is_active and beer.archived_at is not None
        assert catalog.products_count() == count_before - 1  # no cuenta para el plan
        past = Sale.objects.get(id=sale.data['id'])
        assert past.total == Decimal('6000') and past.lines.get().item_id == beer.id  # la venta no cambia
        assert AuditLog.objects.filter(action='catalog.item.archived', entity_id=str(beer.id)).exists()
    assert api.get(f"/api/sales/{sale.data['id']}/").data['lines'][0]['item_name'] == 'Cerveza'


def test_a_product_with_the_name_of_an_archived_one_can_be_created_again(shop):
    open_cash(shop, 'owner')
    assert sell(shop, shop['beer']).status_code == 201
    assert shop['owner'].delete(f"{ITEMS}{shop['beer'].id}/").status_code == 200
    res = shop['owner'].post(ITEMS, {'name': 'Cerveza', 'kind': 'resale', 'unit': 'und', 'price': '7000',
                                         'tax_rate': '0'}, format='json')
    assert res.status_code == 201, res.content
    assert listed(shop['owner']).count(res.data['id']) == 1


def test_a_product_on_an_open_tab_cannot_be_deleted(shop):
    tab = open_table(shop).data
    assert set_lines(shop, tab, [(shop['beer'], '2')]).status_code == 200
    res = shop['owner'].delete(f"{ITEMS}{shop['beer'].id}/")
    assert res.status_code == 400 and 'Mesa 1' in str(res.data)
    with tenant_context(shop['t']):
        assert Item.objects.get(id=shop['beer'].id).archived_at is None


def test_an_ingredient_with_history_is_not_archived(shop):
    flour = item(shop['t'], 'Harina', kind=Item.Kind.RAW_MATERIAL, price='0')
    with tenant_context(shop['t']), transaction.atomic():
        locked = inventory.lock_items([flour.id])[flour.id]
        inventory.post(item=locked, location=inventory.default_location(), type=StockMovement.Type.ADJUSTMENT_IN,
                       quantity=Decimal('5'), user=shop['cashier_user'], reason='conteo')
    res = shop['owner'].delete(f'{ITEMS}{flour.id}/')
    assert res.status_code == 400 and 'desactívalo' in str(res.data)
    with tenant_context(shop['t']):
        assert Item.objects.get(id=flour.id).archived_at is None


def test_a_cashier_cannot_delete_products(shop):
    assert shop['cashier'].delete(f"{ITEMS}{shop['beer'].id}/").status_code == 403
    assert shop['supervisor'].delete(f"{ITEMS}{shop['beer'].id}/").status_code == 403
