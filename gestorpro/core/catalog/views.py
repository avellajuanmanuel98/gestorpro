from decimal import Decimal

from django.apps import apps
from django.db import transaction
from django.db.models import Count, F, ProtectedError, Q
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from gestorpro.core import entitlements
from gestorpro.core.access.permissions import HasTenantPermission
from gestorpro.core.api.views import TenantDetailView, TenantListCreateView
from gestorpro.core.audit import services as audit
from gestorpro.core.inventory import services as inventory
from gestorpro.core.inventory.models import StockMovement

from . import services
from .models import Category, Item, UnitOfMeasure
from .serializers import CategorySerializer, ItemListSerializer, ItemSerializer, UnitSerializer

LIST_PERMS = {'GET': 'catalog.view', 'POST': 'catalog.manage'}
DETAIL_PERMS = {'GET': 'catalog.view', 'PUT': 'catalog.manage', 'PATCH': 'catalog.manage',
                'DELETE': 'catalog.manage'}

# ?group=products | ingredients: las dos pantallas del catálogo
GROUPS = {
    'products': Q(kind__in=Item.PRODUCT_KINDS),
    'ingredients': Q(kind=Item.Kind.RAW_MATERIAL),
}


def _low_stock(qs):
    return qs.exclude(kind=Item.Kind.SERVICE).filter(minimum_stock__gt=0, stock__lte=F('minimum_stock'))


class UnitListView(generics.ListAPIView):
    """Unidades de medida (globales). Cualquier miembro puede listarlas."""
    serializer_class = UnitSerializer
    permission_classes = [HasTenantPermission]
    required_permissions = {'GET': 'catalog.view'}
    pagination_class = None
    queryset = UnitOfMeasure.objects.all()


class CategoryListCreateView(TenantListCreateView):
    model = Category
    serializer_class = CategorySerializer
    required_permissions = LIST_PERMS
    search_fields = ['name']
    ordering = ['name']

    def get_queryset(self):
        qs = super().get_queryset().annotate(items_count=Count('items'))
        if self.request.query_params.get('kind') in Category.Kind.values:
            qs = qs.filter(kind=self.request.query_params['kind'])
        return qs


class CategoryDetailView(TenantDetailView):
    model = Category
    serializer_class = CategorySerializer
    required_permissions = DETAIL_PERMS

    def get_queryset(self):
        return super().get_queryset().annotate(items_count=Count('items'))


class ItemListCreateView(TenantListCreateView):
    model = Item
    required_permissions = LIST_PERMS
    search_fields = ['name', 'code', 'description']
    ordering_fields = ['name', 'price', 'stock', 'avg_cost', 'created_at']
    ordering = ['name', 'id']

    def get_queryset(self):
        qs = super().get_queryset().select_related('category', 'unit').filter(archived_at__isnull=True)
        params = self.request.query_params
        if params.get('group') in GROUPS:
            qs = qs.filter(GROUPS[params['group']])
        if params.get('kind') in Item.Kind.values:
            qs = qs.filter(kind=params['kind'])
        if params.get('category'):
            qs = qs.filter(category_id=params['category'])
        if params.get('is_sellable') is not None:
            qs = qs.filter(is_sellable=params['is_sellable'].lower() == 'true')
        if params.get('is_active') is not None:
            qs = qs.filter(is_active=params['is_active'].lower() == 'true')
        if params.get('low_stock') == 'true':
            qs = _low_stock(qs)
        return qs

    def get_serializer_class(self):
        return ItemListSerializer if self.request.method == 'GET' else ItemSerializer

    def perform_create(self, serializer):
        create_item(serializer, self.request)



@transaction.atomic
def create_item(serializer, request):
    """Alta de un ítem (pantalla o importación): límite del plan + existencia inicial como saldo inicial."""
    if serializer.validated_data['kind'] in Item.PRODUCT_KINDS:
        entitlements.check_limit(request.membership.tenant_id, 'products', services.products_count)
    # La existencia inicial entra al libro como "saldo inicial", no como un número suelto
    initial = serializer.validated_data.pop('stock', None) or Decimal('0')
    item = serializer.save(created_by=request.user)
    audit.record_created(item)
    if initial > 0 and item.tracks_stock:
        locked = inventory.lock_items([item.id])[item.id]
        inventory.post(item=locked, location=inventory.default_location(), type=StockMovement.Type.OPENING,
                       quantity=initial, unit_cost=locked.avg_cost, user=request.user,
                       source=inventory.Source('item', item.id, 'Alta del ítem'))
        item.refresh_from_db()
    return item


class ItemDetailView(TenantDetailView):
    model = Item
    serializer_class = ItemSerializer
    required_permissions = DETAIL_PERMS

    def get_queryset(self):
        return super().get_queryset().select_related('category', 'unit').filter(archived_at__isnull=True)

    @transaction.atomic
    def perform_update(self, serializer):
        becomes_product = (serializer.instance.kind == Item.Kind.RAW_MATERIAL
                           and serializer.validated_data.get('kind') in Item.PRODUCT_KINDS)
        if becomes_product:
            entitlements.check_limit(self.request.membership.tenant_id, 'products', services.products_count)
        super().perform_update(serializer)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        """
        Eliminar un ítem:
          - sin historial, o con solo su saldo inicial: se borra de verdad;
          - un producto con historial (ventas, compras, mesas cobradas): se archiva. Queda
            inactivo y fuera del catálogo, pero ventas, caja e inventario pasados no cambian.
        Responde 204 si se borró y 200 {"archived": true} si se archivó.
        """
        item = self.get_object()
        _refuse_if_on_open_tab(item)
        before, pk = audit.snapshot(item), item.pk
        try:
            with transaction.atomic():
                StockMovement.objects.filter(item=item, type=StockMovement.Type.OPENING).delete()
                item.delete()
        except ProtectedError:
            if item.kind not in Item.PRODUCT_KINDS:
                raise ValidationError('El ingrediente aparece en compras, recetas o producciones; '
                                      'desactívalo en lugar de eliminarlo.') from None
            item.is_active, item.archived_at = False, timezone.now()
            item.save(update_fields=['is_active', 'archived_at', 'updated_at'])
            audit.record('catalog.item.archived', target=item,
                         summary=f'Eliminó «{item.name}» (tenía ventas: su historial se conserva)')
            return Response({'archived': True}, status=status.HTTP_200_OK)
        audit.record_deleted(item, before, pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _refuse_if_on_open_tab(item):
    """Un producto en una cuenta de mesa abierta no se elimina: la cuenta ya no se podría cobrar."""
    if not apps.is_installed('gestorpro.capabilities.tables'):
        return
    TabLine = apps.get_model('tables', 'TabLine')
    line = TabLine.objects.filter(item=item, tab__status='open').select_related('tab').first()
    if line:
        raise ValidationError(f'«{item.name}» está en la cuenta abierta «{line.tab.name}». '
                              'Quítalo de la cuenta o cóbrala antes de eliminarlo.')


class LowStockView(TenantListCreateView):
    """Productos e ingredientes activos en o por debajo de su existencia mínima."""
    model = Item
    serializer_class = ItemListSerializer
    required_permissions = {'GET': 'catalog.view'}
    http_method_names = ['get', 'head', 'options']
    ordering = ['stock', 'name']

    def get_queryset(self):
        qs = _low_stock(super().get_queryset().select_related('category', 'unit').filter(is_active=True))
        if self.request.query_params.get('group') in GROUPS:
            qs = qs.filter(GROUPS[self.request.query_params['group']])
        return qs


class ItemImportView(generics.GenericAPIView):
    """
    POST /api/catalog/import/?group=products|ingredients (multipart `file`):
    vista previa por fila. Con `?confirm=1` crea las filas nuevas y válidas.
    GET  /api/catalog/import/?group=…  → plantilla .xlsx.
    """
    permission_classes = [HasTenantPermission]
    required_permissions = {'GET': 'catalog.manage', 'POST': 'catalog.manage'}

    def get(self, request):
        from django.http import HttpResponse

        from .importer import template
        group = request.query_params.get('group', 'products')
        if group not in ('products', 'ingredients'):
            raise ValidationError({'group': 'Indica products o ingredients.'})
        name = 'plantilla-productos.xlsx' if group == 'products' else 'plantilla-ingredientes.xlsx'
        response = HttpResponse(template(group, request.tenant.vertical == 'bakery'),
                                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename="{name}"'
        return response

    def post(self, request):
        from rest_framework.response import Response

        from .importer import Importer
        importer = Importer(request.query_params.get('group', ''), request)
        results = importer.evaluate()
        summary = {k: sum(1 for r in results if r['status'] == k) for k in ('new', 'exists', 'error')}
        new_categories = sorted({r['new_category'] for r in results if r['status'] == 'new' and r['new_category']})
        if request.query_params.get('confirm') == '1':
            created = importer.commit(results)
            audit.record('catalog.items.imported', summary=f'Importó {len(created)} ítems desde un archivo '
                         f'({summary["exists"]} ya existían, {summary["error"]} con errores)')
            return Response({'created': len(created), **summary, 'new_categories': new_categories})
        return Response({'rows': [{k: v for k, v in r.items() if k != '_data'} for r in results],
                         'summary': summary, 'new_categories': new_categories,
                         'costs_ignored': not importer.can_costs})
