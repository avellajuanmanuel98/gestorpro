"""
Las empresas que ya existen reciben los permisos de Mesas en sus roles de sistema, igual que
en access/defaults.py (las nuevas los reciben al crearse). El módulo queda APAGADO: cada
empresa lo enciende en Configuración → Empresa (o soporte, para un bar o restaurante).
"""
from django.db import migrations

PERMISSIONS = {
    'tables.use': ('tables', 'Abrir cuentas de mesa y agregarles o quitarles productos'),
    'tables.manage': ('tables', 'Configurar las mesas y cancelar cuentas abiertas con productos'),
}
GRANTS = {
    'ADMIN': ['tables.use', 'tables.manage'],
    'SUPERVISOR': ['tables.use', 'tables.manage'],
    'CASHIER': ['tables.use'],
}


def forwards(apps, schema_editor):
    Permission = apps.get_model('access', 'Permission')
    Role = apps.get_model('access', 'Role')
    perms = {}
    for code, (module, description) in PERMISSIONS.items():
        perms[code], _ = Permission.objects.get_or_create(code=code, defaults={'module': module,
                                                                               'description': description})
    for role_code, codes in GRANTS.items():
        for role in Role._base_manager.filter(code=role_code, is_system=True):
            role.permissions.add(*[perms[c] for c in codes])


class Migration(migrations.Migration):
    dependencies = [
        ('tables', '0001_initial'),
        ('access', '0004_support_session'),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
