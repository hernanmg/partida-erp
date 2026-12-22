IA ERP v0.3 — Myanmar SAS y unidades de negocio

1. Detener servidor con Ctrl+C.
2. Copiar esta actualización sobre Documentos\IA-ERP y reemplazar archivos.
3. Ejecutar:

python manage.py makemigrations organization sales purchases
python manage.py migrate
python manage.py seed_myanmar
python manage.py runserver

Crea Myanmar SAS (CUIT 30-71877256-3), Birmania, IA Uniformes e IA Sports.
Agrega centros de costos y asignación obligatoria de compras y ventas.

Si había compras de prueba previas, borrarlas desde /admin antes de migrar evita que Django pida valores temporales.
