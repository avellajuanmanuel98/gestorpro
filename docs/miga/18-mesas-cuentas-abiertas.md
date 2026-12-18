# Documento 18 — Mesas y cuentas abiertas

| | |
|---|---|
| **Estado** | Implementado en la rama `claude/zen-johnson-hhz8hm` |
| **Fecha** | 2026-12-18 |
| **Para quién** | Gastrobar (primer cliente de mensualidad): 6 mesas, cuentas que se pagan al final, sin propina |

## Qué hace

Módulo opcional **Mesas y cuentas abiertas** (`tables`), apagado por defecto. Se enciende por empresa en **Configuración → Empresa**. La Favorita no cambia nada.

En **Vender** aparece arriba **Mesas | Venta rápida**:

- **Mesas:** cuadrícula de mesas libres u ocupadas, con su total, la hora y el número de productos. Se actualiza sola cada 15 s. Debajo están las **cuentas con nombre** (barra, para llevar).
- Al tocar una mesa se abre su cuenta y se agregan productos. **Guardar en la mesa** la deja abierta y vuelve a la cuadrícula; en otra ronda se abre otra vez y se agrega lo nuevo.
- **Precuenta:** imprime lo que va, sin cobrar.
- **Cobrar:** usa la misma ventana de cobro de siempre (billetes, teclado, varios medios, cajón). La cuenta se convierte en una **venta normal**, así que caja, inventario, reportes y cierre funcionan igual. La mesa queda libre.
- **Cancelar cuenta:** si está vacía, la cancela cualquiera. Si tiene productos, solo la dueña o un supervisor, y con un motivo que queda en la auditoría.
- Si la empresa aún no tiene mesas, la dueña o un supervisor indica cuántas y se crean como "Mesa 1, Mesa 2…".

## Reglas (servidor)

- **Una cuenta abierta por mesa:** hay una restricción en la base. Abrir una mesa ocupada devuelve su cuenta.
- **La cuenta guarda solo producto y cantidad.** El precio lo pone el servidor al cobrar. La cuadrícula muestra el precio vigente como vista previa.
- **Dos personas editando la misma mesa:** cada cambio sube la `version`. Quien guarda con una versión vieja recibe 409 y su pantalla recarga lo guardado, así nadie borra sin saber lo que agregó otro.
- **Cobro:** usa `sales.complete_sale` en la misma transacción. O la cuenta queda cobrada con su venta, o no pasa nada (por ejemplo, sin turno de caja o con pago incompleto). Un reintento con el mismo `client_uuid` no duplica la venta.
- **Quitar productos** de una cuenta queda en la auditoría ("Quitó de «Mesa 1»: 2 Cerveza").
- **Permisos:** `tables.use` lo tienen cajero, supervisor y administrador; `tables.manage` (crear mesas y cancelar cuentas con productos) lo tienen supervisor y administrador. La dueña tiene todo. La migración `0002` da estos permisos a los roles de las empresas existentes.
- **Aislamiento:** las tres tablas son `TenantModel`, con Row-Level Security automática. Hay tests de aislamiento para ver, abrir, editar, cobrar y cancelar cuentas de otra empresa, y para meter productos de otra empresa en una cuenta.

## Pendiente (segunda etapa, si el local lo pide)

- Dividir la cuenta entre varias personas.
- Pasar productos de una mesa a otra o juntar mesas.
- Comandas impresas en cocina o barra.
- Impuesto al consumo (8 %): hoy cada producto tiene su porcentaje en el campo "IVA". El rótulo y el reporte se ajustan cuando el contador lo confirme.

## Pruebas

- `tests/core/test_tables.py` (14).
- `tests/isolation/test_tables_isolation.py` (3).
- `tests/e2e/test_tables_flow.py`: dos rondas en la Mesa 3, precuenta, cobro con billete de $50.000, mesa libre; venta de $37.000 y el inventario descontado.
