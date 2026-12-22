# IA ERP Administrativo 1.0 - estado de implementación

Trabajo exclusivo en copia de desarrollo. Originales y respaldos excluidos.

1. Unificar operaciones empresariales en administration, reutilizando organización,
   proveedores, clientes, cuentas financieras y plan/asientos Django existentes.
   Los circuitos antiguos se retiran del enrutamiento para impedir cargas paralelas.
2. Operación única atómica: documento/cancelación + asiento + movimiento o cheque.
   Bloqueos de PostgreSQL para numeración, saldos e idempotencia. Registros inmutables.
3. Pantallas, PDF/QR en borrador, revisión obligatoria, notas vinculadas, informes.
4. Pruebas ficticias: extremos, repetición, fallas y concurrencia. Base nueva vacía;
   NO usar los datos de las restauraciones como datos de prueba.
5. Lanzador local, documentación, historial Git y entrega comprobada.

No presentar como terminada hasta completar pruebas de circuitos, integridad y UI.
