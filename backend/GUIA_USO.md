# Guía de uso — Administrativo 1.0

## Abrir y cerrar

1. Abra la carpeta `desarrollo\v1_0` dentro de la recuperación.
2. Haga doble clic en **Abrir IA ERP.cmd**. El sistema prepara su entorno local y
   abre el navegador con acceso de propietario a la demostración.
3. Al terminar, pulse **Cerrar entorno** en la ventana de control.

Use únicamente datos y archivos ficticios. No hay conexiones con bancos ni con ARCA.
Todas las pantallas indican que se trata de una demostración.

## Proveedores y clientes

En Proveedores o Clientes puede buscar por nombre o CUIT, crear una contraparte y
abrir «Ver» para editarla. El CUIT se normaliza y no se permiten duplicados en el
mismo maestro. No se cambia un CUIT que ya tenga comprobantes contabilizados.
Un cambio de nombre no altera el nombre histórico conservado en los comprobantes.

## Compras, ventas y notas

En Comprobantes y cuentas corrientes, seleccione Nuevo comprobante. Indique el
circuito, la unidad y su centro, la contraparte, el tipo de comprobante y su número.
Los importes son siempre positivos; el tipo Nota de crédito determina la reversión.
Las notas deben vincularse a una factura de la misma empresa, unidad, centro,
contraparte, moneda y letra. Cada nota de débito conserva su propio vencimiento y saldo.

El total debe ser neto antes de descuento, menos descuento, más IVA y otros impuestos.
ARS usa cotización uno. USD requiere una cotización explícita. Emisor y receptor
deben coincidir con las contrapartes. Confirme la revisión antes de guardar.

Una nota de crédito se aplica al saldo pendiente de su factura. No puede superar
ese saldo; devoluciones de dinero y saldos a favor requieren un circuito posterior.

## PDF y QR

Cargue un PDF digital de hasta 10 MB, pegue un QR o utilice la cámara cuando su
navegador permita leerlo. La lectura solo propone datos. Revise todos los campos y
abra «Ver PDF original» cuando haya un adjunto. El QR no es una validación contra ARCA.
Las discrepancias con los datos del QR impiden contabilizar hasta su aclaración.
No se crea ningún proveedor ni se contabiliza automáticamente al subir el archivo.

## Pagos y cobranzas

Abra un comprobante y elija Registrar pago / cobro. El capital disminuye su saldo;
las comisiones e intereses se registran por separado. La cuenta debe corresponder
a la empresa y moneda del comprobante. En efectivo se exige una caja; para los
otros medios, una cuenta bancaria. Cada transferencia requiere referencia bancaria.

Se permiten cancelaciones parciales y totales. Reenviar la misma operación no la
duplica. Reutilizar una referencia bancaria de la misma cuenta se rechaza.

Al entregar un cheque físico o eCheq se cancela la deuda comercial y se registra la
obligación de pago. La cuenta bancaria se reduce cuando se registra el débito en
Cheques / eCheq. Las comisiones e intereses de ese instrumento se ingresan al débito.

En cobros se admiten efectivo y transferencia, con comisiones descontadas del ingreso.

## Tesorería e informes

Cajas y bancos muestran saldos por cuenta y moneda; no se suman pesos y dólares.
Transferir registra el egreso de origen, el ingreso de destino y la comisión. Las
cuentas deben pertenecer a la misma empresa y moneda. Los fondos iniciales de la
demostración tienen una contrapartida contable; no son un saldo editable.

Los filtros de Comprobantes permiten ver pendientes y vencidos. Diario, mayor y
sumas y saldos permiten consultar empresa, unidad, centro y fechas. El mayor muestra
el acumulado dentro del período filtrado. Trazabilidad identifica usuario, fecha,
operación y asiento. Los asientos contabilizados no se editan ni se eliminan.

El panel muestra volúmenes de comprobantes, con impuestos y notas, convertidos a ARS
a la cotización original. No muestra esos importes como rentabilidad.
