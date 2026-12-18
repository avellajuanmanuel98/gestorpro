"""
Mesas y cuentas abiertas (bares, gastrobares, restaurantes pequeños).

La cuenta de una mesa se va llenando durante la visita y se cobra al final. Al
cobrarla se convierte en una venta NORMAL del Core (sales.complete_sale): caja,
inventario, reportes y cierre funcionan igual que en la venta de mostrador. Por
eso la cuenta guarda solo qué y cuánto: el precio lo pone el servidor al cobrar.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q

from gestorpro.core.tenancy.db import TenantModel


class DiningTable(TenantModel):
    name = models.CharField(verbose_name='nombre', max_length=40)
    sort = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        verbose_name = 'Mesa'
        verbose_name_plural = 'Mesas'
        ordering = ['sort', 'id']
        constraints = [models.UniqueConstraint(fields=['tenant', 'name'], name='dining_table_unique_name')]

    def __str__(self):
        return self.name


class OpenTab(TenantModel):
    class Status(models.TextChoices):
        OPEN = 'open', 'Abierta'
        PAID = 'paid', 'Cobrada'
        CANCELLED = 'cancelled', 'Cancelada'

    table = models.ForeignKey(DiningTable, verbose_name='mesa', on_delete=models.PROTECT, null=True, blank=True,
                              related_name='tabs')
    name = models.CharField(verbose_name='nombre', max_length=60)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    # Sube con cada cambio: si dos personas editan la misma mesa a la vez, la segunda se entera
    version = models.PositiveIntegerField(default=1)
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='+')
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name='+')
    sale = models.OneToOneField('sales.Sale', on_delete=models.PROTECT, null=True, blank=True, related_name='tab')
    cancel_reason = models.CharField(max_length=200, blank=True, default='')

    class Meta(TenantModel.Meta):
        verbose_name = 'Cuenta abierta'
        verbose_name_plural = 'Cuentas abiertas'
        ordering = ['created_at', 'id']
        constraints = [
            # Una mesa tiene a lo sumo una cuenta abierta
            models.UniqueConstraint(fields=['tenant', 'table'], condition=Q(status='open'),
                                    name='open_tab_one_per_table'),
        ]

    def __str__(self):
        return self.name

    @property
    def is_open(self):
        return self.status == self.Status.OPEN


class TabLine(TenantModel):
    tab = models.ForeignKey(OpenTab, on_delete=models.CASCADE, related_name='lines')
    item = models.ForeignKey('catalog.Item', on_delete=models.PROTECT, related_name='+')
    quantity = models.DecimalField(max_digits=14, decimal_places=4)

    class Meta(TenantModel.Meta):
        verbose_name = 'Producto de la cuenta'
        ordering = ['id']
        constraints = [
            models.UniqueConstraint(fields=['tab', 'item'], name='tab_line_unique_item'),
            models.CheckConstraint(condition=Q(quantity__gt=0), name='tab_line_quantity_positive'),
        ]
