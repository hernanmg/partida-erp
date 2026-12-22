# IA ERP (Myanmar SAS)

ERP administrativo-contable en Django para Myanmar SAS (CUIT 30-71877256-3), con las unidades Birmania, IA Uniformes e IA Sports. Uso en Argentina: ARS/USD, IVA, comprobantes ARCA.
El análisis completo está en `docs/ANALISIS.md`. Los límites aceptados y pendientes están en `SUPUESTOS_Y_LIMITACIONES.md`.

> BORRADOR. Las secciones "Cómo correr" y "Configuración" se completan cuando el entorno deje de depender de DPAPI (paso 2 del plan en ANALISIS.md).

## Stack
- Python 3.13, Django 5.2, PostgreSQL 17 (psycopg 3), waitress como servidor local.
- Lectura de comprobantes: pypdf, pypdfium2, pdfplumber, Pillow, tesseract (OCR).
- Lanzador de escritorio en Tkinter (`launcher_validation.py`). Solo Windows.

## Cómo correr (completar)
- `python -m venv .venv` y luego `.venv\Scripts\pip install -r requirements.txt`
- Copiar `.env.example` a `.env` y completarlo.
- `python manage.py migrate`, después `python manage.py seed_myanmar`
- `python manage.py runserver 127.0.0.1:18026`
- Tests: `python manage.py test` (necesitan PostgreSQL; no usar SQLite).

## Mapa del código (app/)
- `administration/`: núcleo vigente. Bandeja de comprobantes, motor PDF/QR/OCR (`receipt_*.py`), revisión, operaciones, pagos y cobros (`services.py`).
- `closing/`: cierre mensual, conciliación ARCA y bancaria, libros, informe IVA.
- `accounting/`: plan de cuentas, asientos, partida doble.
- `organization/`: empresa, unidades de negocio, centros de costo, proyectos.
- `suppliers/`, `sales/`: maestros por CUIT.
- `mobile/`, `iphone_access/`: PWA, permisos (`mobile/permissions.py`, `business_access.py`), TOTP.
- `financehub/`, `purchases/`, `treasury/`: **heredados de la v0.x**. No agregar funcionalidad ahí sin consultar; está pendiente decidir si se retiran.

## Reglas contables (no negociables)
- Montos siempre con `Decimal`, cuantizados a centavos. Nunca `float`.
- Todo asiento debe balancear (debe = haber). Se crea dentro de `transaction.atomic`.
- Las operaciones contabilizadas no se editan ni se borran: se corrigen con un asiento o una operación inversa.
- Respetar las claves de reintento (idempotencia) y el bloqueo concurrente que ya existen en `administration/services.py`.
- Comprobantes: neto − descuento + IVA + otros tributos = total. En la Factura C no se discrimina IVA. El IVA va por alícuota.
- No cambiar el plan de cuentas ni el tratamiento impositivo sin validación de la contadora.

## Forma de trabajar
- Antes de corregir un bug, escribir un test que lo reproduzca.
- Cambios de modelo siempre con migración. Nunca editar migraciones ya aplicadas.
- No romper la suite existente: correr los tests del módulo afectado antes de terminar.
- Interfaz en español rioplatense, sin términos en inglés visibles ("Factura", no "Invoice").
- Código legible: nada de one-liners con `;` en código nuevo. Si se toca una función densa, se puede reformatear en un commit aparte.

## Nunca
- Commitear `.env`, `private/`, `media/`, dumps (`*.dump`), backups ni logs.
- Conectarse a ARCA, bancos o servicios externos sin pedido explícito.
- Usar datos reales en tests: solo los escenarios ficticios de `fixtures/`.
