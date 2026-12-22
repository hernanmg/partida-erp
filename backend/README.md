# IA ERP Administrativo 1.0 — demostración de Myanmar SAS

Esta es la copia de desarrollo aislada. No es una instalación de producción.
Trabaja con una base nueva que contiene exclusivamente datos ficticios.

Para abrirla: doble clic en **Abrir IA ERP.cmd**, en la carpeta superior a `app`.
Se abre una ventana de control y el navegador. No se requiere una contraseña de
demostración ni ejecutar comandos. Mantenga abierta la ventana de control y use
**Cerrar entorno** al terminar. Si cierra el navegador, **Abrir sistema** permite volver.

El acceso automático se limita al equipo local y a un ticket firmado de un solo
uso. No debe reutilizarse este mecanismo en producción.

Guía empresarial: `GUIA_USO.md`. Supuestos y límites: `SUPUESTOS_Y_LIMITACIONES.md`.
Informe de entrega y resultados: carpeta superior a `app`.

Arquitectura: Django/PostgreSQL existentes. `administration` coordina documentos,
cancelaciones, tesorería y auditoría mediante transacciones atómicas. Reutiliza
maestros de organization, suppliers, sales, treasury y el plan/asientos de accounting.
Los antiguos circuitos financieros no tienen rutas activas en esta versión.
Las tablas históricas se mantienen para preservar la estructura; no se migraron
datos empresariales a la demostración.

PostgreSQL aplica inmutabilidad, validación de partida doble y controles diferidos
que exigen completar la operación y conciliar cuentas corrientes y caja/bancos en ARS.
El servicio serializa operaciones por empresa y usa bloqueos por clave de reintento.
La numeración de asientos usa una secuencia global segura para concurrencia; puede
tener saltos por operaciones fallidas y no debe interpretarse como numeración fiscal.

Las modificaciones de estructura se aplican exclusivamente a la base de demostración
y a su base automática de pruebas, en el puerto 55432. Las credenciales originales
no forman parte de esta copia. `.env`, archivos adjuntos y logs se excluyen de Git.

No actualizar paquetes, importar saldos reales ni ejecutar comandos de carga antiguos
sin revisar las instrucciones de recuperación y el alcance autorizado.
