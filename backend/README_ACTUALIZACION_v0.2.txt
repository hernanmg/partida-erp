IA ERP v0.2 — Actualización contable

1. Detener el servidor en VS Code con Ctrl+C.
2. Copiar todo el contenido de esta carpeta sobre Documentos\IA-ERP.
   Aceptar "Reemplazar archivos".
   El paquete NO incluye .env ni .venv, por lo tanto conserva tu configuración.
3. En VS Code, con (.venv) activo, ejecutar:

python manage.py makemigrations accounting treasury
python manage.py migrate
python manage.py runserver

4. Abrir http://127.0.0.1:8000

Incluye:
- Dashboard financiero
- Plan de cuentas
- Asientos y Libro Diario
- Balance de sumas y saldos
- Cajas y bancos
- Movimientos de tesorería
- Integración con compras y proveedores

Esta sigue siendo una versión de desarrollo y validación interna.
