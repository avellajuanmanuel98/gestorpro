from rest_framework import serializers

from gestorpro.core.customers.models import Customer
from gestorpro.core.sales.serializers import PaymentInputSerializer

from .models import DiningTable, OpenTab, TabLine


def _user_name(user):
    return (user.full_name or user.email) if user else None


class TabLineSerializer(serializers.ModelSerializer):
    """Producto de la cuenta con su precio VIGENTE (vista previa: el precio final lo pone el cobro)."""
    name = serializers.CharField(source='item.name')
    unit = serializers.CharField(source='item.unit.code')
    unit_symbol = serializers.CharField(source='item.unit.symbol')
    price = serializers.DecimalField(source='item.price', max_digits=14, decimal_places=2)
    tax_rate = serializers.DecimalField(source='item.tax_rate', max_digits=5, decimal_places=2)

    class Meta:
        model = TabLine
        fields = ['item', 'name', 'unit', 'unit_symbol', 'price', 'tax_rate', 'quantity']


class OpenTabSerializer(serializers.ModelSerializer):
    lines = TabLineSerializer(many=True, read_only=True)
    opened_by_name = serializers.SerializerMethodField()
    opened_at = serializers.DateTimeField(source='created_at', read_only=True)
    sale_number = serializers.CharField(source='sale.number', default=None, read_only=True)

    class Meta:
        model = OpenTab
        fields = ['id', 'table', 'name', 'status', 'version', 'opened_at', 'opened_by_name', 'lines', 'sale',
                  'sale_number']
        read_only_fields = fields

    def get_opened_by_name(self, obj):
        return _user_name(obj.opened_by)


class TableSerializer(serializers.ModelSerializer):
    """Mesa con su cuenta abierta (si la tiene), para la cuadrícula de Mesas."""
    tab = serializers.SerializerMethodField()

    class Meta:
        model = DiningTable
        fields = ['id', 'name', 'sort', 'tab']
        read_only_fields = ['id', 'sort', 'tab']

    def get_tab(self, obj):
        tab = self.context.get('open_tabs', {}).get(obj.id)
        return OpenTabSerializer(tab).data if tab else None


class CreateTablesSerializer(serializers.Serializer):
    count = serializers.IntegerField(min_value=1, max_value=50)


class OpenTabInputSerializer(serializers.Serializer):
    table = serializers.PrimaryKeyRelatedField(queryset=DiningTable.objects, required=False, allow_null=True)
    name = serializers.CharField(max_length=60, required=False, allow_blank=True)


class TabLineInputSerializer(serializers.Serializer):
    item = serializers.IntegerField()
    quantity = serializers.DecimalField(max_digits=14, decimal_places=4)


class SetLinesSerializer(serializers.Serializer):
    version = serializers.IntegerField()
    lines = TabLineInputSerializer(many=True)


class ChargeSerializer(serializers.Serializer):
    client_uuid = serializers.UUIDField()
    customer = serializers.PrimaryKeyRelatedField(queryset=Customer.objects, required=False, allow_null=True)
    discount = serializers.DecimalField(max_digits=14, decimal_places=2, required=False)
    payments = PaymentInputSerializer(many=True)


class CancelSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)
