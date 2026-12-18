from django.db.models import Prefetch
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from gestorpro.core.access.permissions import HasTenantPermission
from gestorpro.core.sales.serializers import SaleSerializer

from . import services
from .models import DiningTable, OpenTab, TabLine
from .serializers import (
    CancelSerializer,
    ChargeSerializer,
    CreateTablesSerializer,
    OpenTabInputSerializer,
    OpenTabSerializer,
    SetLinesSerializer,
    TableSerializer,
)


def _tabs():
    return OpenTab.objects.select_related('opened_by', 'sale').prefetch_related(
        Prefetch('lines', queryset=TabLine.objects.select_related('item__unit')))


class TablesBase(APIView):
    permission_classes = [HasTenantPermission]
    required_module = 'tables'


class TableListView(TablesBase):
    """GET: mesas con su cuenta abierta y cuentas con nombre. POST {count}: agrega mesas."""
    required_permissions = {'GET': 'tables.use', 'POST': 'tables.manage'}

    def get(self, request):
        open_tabs = list(_tabs().filter(status=OpenTab.Status.OPEN))
        by_table = {t.table_id: t for t in open_tabs if t.table_id}
        tables = DiningTable.objects.filter(is_active=True)
        return Response({
            'tables': TableSerializer(tables, many=True, context={'open_tabs': by_table}).data,
            'named_tabs': OpenTabSerializer([t for t in open_tabs if not t.table_id], many=True).data,
        })

    def post(self, request):
        data = CreateTablesSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.create_tables(data.validated_data['count'])
        return self.get(request)


class TabOpenView(TablesBase):
    """POST {table} o {name}: abre la cuenta (o devuelve la que ya tiene la mesa)."""
    required_permissions = {'POST': 'tables.use'}

    def post(self, request):
        data = OpenTabInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tab, created = services.open_tab(user=request.user, table=data.validated_data.get('table'),
                                         name=data.validated_data.get('name', ''))
        return Response(OpenTabSerializer(_tabs().get(pk=tab.pk)).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class TabDetailView(TablesBase, generics.RetrieveAPIView):
    required_permissions = {'GET': 'tables.use'}
    serializer_class = OpenTabSerializer

    def get_queryset(self):
        return _tabs()


class TabLinesView(TablesBase):
    """PUT {version, lines}: reemplaza los productos de la cuenta."""
    required_permissions = {'PUT': 'tables.use'}

    def put(self, request, pk):
        data = SetLinesSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        services.set_lines(user=request.user, tab_id=pk, version=d['version'], lines=d['lines'])
        return Response(OpenTabSerializer(_tabs().get(pk=pk)).data)


class TabChargeView(TablesBase):
    """POST {client_uuid, payments, customer?, discount?}: cobra la cuenta como una venta normal."""
    required_permissions = {'POST': 'tables.use'}

    def post(self, request, pk):
        data = ChargeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        sale, created = services.charge_tab(membership=request.membership, tab_id=pk, client_uuid=d['client_uuid'],
                                            payments=d['payments'], customer=d.get('customer'),
                                            discount=d.get('discount'))
        body = SaleSerializer(sale, context={'request': request}).data
        return Response(body, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class TabCancelView(TablesBase):
    required_permissions = {'POST': 'tables.use'}

    def post(self, request, pk):
        data = CancelSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        tab = services.cancel_tab(membership=request.membership, tab_id=pk,
                                  reason=data.validated_data.get('reason', ''))
        return Response(OpenTabSerializer(_tabs().get(pk=tab.pk)).data)
