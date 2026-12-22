# Supuestos, límites y validación profesional pendiente

## Validar con contador antes de uso empresarial

- El plan de cuentas es orientativo. Otros impuestos se agrupan en el costo/gasto
  de compra o en la base de ingreso de venta; no se separan percepciones,
  retenciones, impuestos recuperables, exentos ni no gravados. Deben definirse
  cuentas y tratamiento tributario con el contador.
- IVA se registra por el importe revisado por el usuario. Se controlan signos,
  fórmula total y ausencia de IVA discriminado en C. No se determina el crédito
  fiscal legalmente computable ni se valida la condición fiscal de cada operación.
- Los registros B/M y las notas conservan su tipo y letra; no se implementan reglas
  de emisión, retenciones especiales ni presentaciones impositivas.
- ARS y USD son las monedas admitidas. Los comprobantes, pagos y diferencias entre
  cotizaciones se llevan a ARS con redondeo a centavos. La última cancelación o nota
  absorbe el residuo del valor contable de la deuda. Valuación de tenencias USD al
  cierre, resultados por tenencia y conversión entre cuentas de monedas distintas
  no están incluidos. Las cotizaciones son manuales y deben documentarse.
- Las notas de crédito requieren saldo pendiente y se aplican a una única factura
  de igual cotización. Reintegros de pagos previos y saldos a favor quedan pendientes.
- Los fondos iniciales se contrapartidan a una cuenta de patrimonio de demostración.
  La carga de saldos reales exigirá un asiento de apertura acordado y conciliado.
- La secuencia de asientos es segura para concurrencia pero admite saltos tras
  transacciones fallidas. La numeración fiscal del comprobante se ingresa desde
  el documento externo y no es emitida por IA ERP.

## Límites operativos explícitos de esta demostración

- No se conecta a bancos, ARCA, WhatsApp, correo externo ni servicios de inteligencia
  artificial. No emite facturas electrónicas, no valida CAE en línea ni presenta IVA.
- Proveedores y clientes se identifican por CUIT válido. Clientes identificados
  solo por DNI o consumidor final sin CUIT requieren ampliar el maestro y revisar
  las reglas documentales con el contador antes de usarlos.
- PDF digital y QR admitidos; los PDF escaneados requieren transcripción manual.
  El lector propone datos y puede necesitar corrección. Cámara/QR depende del
  navegador y hardware; no se ha certificado cada dispositivo físico.
- Pagos: efectivo, transferencia, cheque propio y eCheq propio. No se implementan
  cheques de terceros, tarjetas, préstamos, rechazos, devoluciones o anulaciones de
  pagos ya contabilizados. No se habilita la edición o eliminación como sustituto.
- Cobros: efectivo y transferencia. No se asigna un único pago a varias facturas.
- Los ajustes manuales excluyen bancos, cajas, clientes, proveedores y cheques para
  preservar la conciliación de sus circuitos. No hay cierres de ejercicio/período
  ni estados contables o certificaciones legales.
- El acceso automático de propietario solo es válido para esta demostración local
  con datos ficticios. Usuarios, roles por empresa, recuperación de contraseñas,
  acceso de red, HTTPS y despliegue productivo requieren otra etapa.
- No se importaron registros históricos reales. Las restauraciones verificadas se
  conservan separadas. La coexistencia de tablas heredadas no implica que sus datos
  se hayan incorporado a los nuevos circuitos.
- El servidor web incluido es para uso local de prueba; no es un servidor productivo.

## Propuesta de puesta en marcha

1. Revisión del propietario con escenarios ficticios y registro de diferencias
   respecto del trabajo cotidiano, incluyendo ventas minoristas de Birmania.
2. Validación del contador sobre cuentas, impuestos, monedas, notas, aperturas,
   cierres y numeración; acordar los límites operativos aceptables para el piloto.
3. Completar los circuitos pendientes necesarios para ese piloto y los permisos
   de usuarios, manteniendo la misma suite de integridad como control de regresión.
4. Importación ensayada de maestros e históricos a otra base de preproducción;
   conciliación documentada de proveedores, clientes, bancos e instrumentos.
5. Copia adicional fuera del disco actual, respaldos periódicos con restauración,
   instalación productiva segura y autorización expresa de puesta en marcha.

Nada de esta etapa autoriza el uso fiscal o el despliegue en producción.
