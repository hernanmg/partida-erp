# Historial de versiones

### Revisión técnica r2 de la entrega

- Detalle original de gastos, intereses y cotización conservado de forma inmutable
  en cada nueva operación, además del asiento y sus documentos específicos.
- El débito de cheque permite consultar esos importes en su moneda original.
- Etiquetas de operación y medios de pago expresadas en español en las consultas.

## 1.0.0-demo — 4 de noviembre de 2026

- Operación administrativa única, atómica, identificada por clave de reintento.
- Pagos y cobranzas parciales/totales, referencia bancaria única y bloqueo concurrente.
- Documentos de compra/venta y notas vinculadas, descuentos, monedas y cotizaciones.
- Lectura de PDF/QR pendiente de revisión, sin altas ni contabilización automáticas.
- Partida doble, numeración concurrente y asientos protegidos desde PostgreSQL.
- Cheques/eCheq: entrega y débito separados; comisiones e intereses completos.
- Transferencias con origen, destino y comisión; saldos financieros derivados.
- Cuentas corrientes conciliadas con sus importes originales y valor contable ARS.
- Maestros con CUIT canónico y protección de identidad después de contabilizar.
- Diario, mayor, sumas y saldos, filtros de dimensiones y vencimientos.
- Indicadores de volumen correctamente identificados; trazabilidad de operaciones.
- Base nueva ficticia, suite automática de regresión, concurrencia y fallas inducidas.
- Lanzador local de demostración y documentación de supuestos profesionales.

Los intentos de pruebas y su resultado final se conservan en la carpeta superior.
Esta versión no modifica los originales, sus respaldos ni las bases restauradas.
