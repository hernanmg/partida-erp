# IA ERP (Myanmar SAS): análisis del código recibido

Fecha: 22/12/2026. Análisis solo de lectura; no se modificó ningún archivo original.

## 1. Mapa de carpetas: qué es cada cosa

Raíz recibida: `D:\Dev\IA-ERP\IA-ERP-Recuperacion\2026-11-04-01\`

| Carpeta | Qué es | ¿Hace falta? |
|---|---|---|
| `validacion_myanmar_v1_3\` | **Versión más nueva y completa** (v1.3 + acceso remoto, unidades y mejoras de QR). El código está en `app\`. | **Sí. Es la base del proyecto.** |
| `validacion_myanmar_v1_3\app\` | Proyecto Django: 13 apps, unos 10.000 líneas de Python sin contar migraciones, 222 tests | **Sí: esto va al repo** |
| `validacion_myanmar_v1_3\*.py` (launcher, bootstrap, validation_env, backup, remote) | Lanzador de escritorio (Tkinter), creación de la base y backups | Sí, pero hay que adaptarlo (ver 3) |
| `validacion_myanmar_v1_3\iphone_runtime\`, `receipt_runtime\`, `security_runtime\` | Librerías de Python copiadas a mano (~250 MB): Django 5.2.19, waitress, Pillow, pypdf 6, pypdfium2, pdfplumber, tesseract, webauthn, cryptography | Reemplazables por un `requirements.txt` |
| `validacion_myanmar_v1_3\private\` | Base PostgreSQL propia, secretos cifrados (DPAPI), TOTP de la contadora, logs, adjuntos | **No se puede usar en tu PC** (ver 3). Nunca va a git. |
| `validacion_myanmar_v1_3\qa_qr_20261120\`, `qa_recepcion_integral\` | Imágenes y PDF de prueba para el lector QR/PDF | Útiles como *fixtures* de tests |
| `desarrollo\.venv\` | Entorno Python que usa el `.cmd` | Roto en tu PC (ver 3) |
| `desarrollo\v1_0` … `v1_3\` | Versiones anteriores como copias de carpeta, con informes de entrega | Solo como historia. **`v1_3\Evaluacion contadora\`** sirve: guías, escenarios ficticios con resultados esperados y actas. |
| `desarrollo\app\` | Copia de la v0.5 (la misma que `D:\Dev\IA-ERP - DEV`) | No |
| `proyectos\` | 8 copias de las carpetas originales (v0.x, backups de agosto) | No, salvo como archivo histórico |
| `postgresql\ia_erp.dump`, `ia_erp_dev.dump` | Dumps de las bases originales v0.x. **Pueden tener datos reales.** | Guardar aparte, fuera de git |
| `pruebas\`, `verificacion\` | Cluster de pruebas y manifiestos SHA-256 de la preservación | No |

`validacion_myanmar_v1_3\app` contiene todo lo de `desarrollo\v1_3\app`. Además tiene 14 archivos que la otra no tiene y otros 25 con cambios posteriores.

## 2. Arquitectura (v1.3)

- **Arranque:** `IA ERP — Validación Myanmar SAS.cmd` ejecuta `..\desarrollo\.venv\Scripts\pythonw.exe launcher_validation.py`. Ese script abre una ventana Tkinter que:
  1. levanta un cluster PostgreSQL propio (`private\postgresql`, puerto 55436) con `pg_ctl`;
  2. verifica la identidad de la base (tabla `validation_identity`);
  3. sirve Django con **waitress** en `127.0.0.1:18026` y solo acepta conexiones locales;
  4. abre el navegador en `/inicio/`.
  Además tiene botones para activar las cuentas `propietario` y `contadora` y para hacer un backup cifrado.
- **Configuración:** `app\ia_erp\settings.py` importa `validation_env.py`, que descifra con DPAPI de Windows la clave de Django y las contraseñas de la base. No hay `.env`.
- **Apps Django:**
  - `administration`: núcleo nuevo. Recepción de comprobantes, motor de lectura PDF/QR/OCR, revisión, operaciones, pagos y cobros.
  - `closing`: cierre mensual, conciliación ARCA y bancaria, libros e informes IVA.
  - `mobile` e `iphone_access`: acceso desde el celular (PWA), permisos y TOTP.
  - `accounting`: plan de cuentas, asientos, partida doble.
  - `organization`: empresa, unidades de negocio y centros de costo.
  - `suppliers`, `sales`, `purchases`, `treasury`.
  - `financehub`: **código heredado de la v0.5** que convive con `administration`.
- **Base:** PostgreSQL 17, con un usuario de aplicación sin privilegios de superusuario. Se revocan `UPDATE` y `DELETE` sobre las tablas de auditoría.

## 3. Por qué no arranca en tu PC

En orden. Cualquiera de estos puntos lo frena, y como usa `pythonw.exe` **falla sin mostrar ningún error**.

1. **El venv está atado a la PC original.** `desarrollo\.venv\pyvenv.cfg` apunta a `C:\Users\sanch\AppData\Local\Programs\Python\Python313`. Ese es el path "hardcodeado". Un venv no se puede mover de máquina.
2. **La ruta de PostgreSQL está fija.** `validation_env.py` usa `C:\Program Files\PostgreSQL\17\bin`.
3. **Los secretos están cifrados con DPAPI del usuario `sanch`.** `private\configuration.dpapi` (contraseñas de la base y clave de Django), el TOTP de la contadora y los backups `.dpapi` **solo se pueden descifrar con la cuenta de Windows de esa persona, en esa PC**. En tu máquina no se pueden abrir nunca. Por eso la base que vino en `private\postgresql` no te sirve tal cual. Según los informes, solo tenía datos ficticios: empresa, unidades, 13 cuentas y 2 comprobantes en bandeja.
4. **El nombre de la carpeta está controlado.** `validation_env.py` aborta si la carpeta no se llama exactamente `validacion_myanmar_v1_3` o si está dentro de OneDrive.
5. **Solo funciona en Windows** (`ctypes.windll`, DPAPI, mutex con nombre).
6. **Las dependencias están dispersas.** El venv tiene Django 5.2.4 y pypdf 5.9, pero el código antepone `iphone_runtime\python` al `sys.path`, así que en realidad usa Django 5.2.19 y pypdf 6.21. `app\requirements.txt` está desactualizado: tiene 4 líneas y le faltan waitress, Pillow, pypdfium2, pdfplumber, webauthn, cryptography, qrcode, etc.

**Conclusión:** no conviene "arreglar el path". Hay que **arrancar de cero el entorno**: Python, venv y base nuevos, y secretos en `.env`. El código sí se reutiliza.

## 4. Fortalezas

- **Núcleo contable serio.** Usa `Decimal` en todos lados (no hay ningún `float(`). La partida doble se controla, las operaciones son atómicas con clave de reintento y la numeración de asientos es segura ante concurrencia. Las tablas de auditoría están protegidas a nivel de base.
- **Tests.** Hay 222 funciones de test (unas 2.000 líneas) en `administration`, `closing`, `mobile`, `iphone_access` y `organization`. Cubren recepción, QR, cierre, permisos y acceso. Según el último informe pasaban 200 de 200.
- **Lectura de comprobantes avanzada.** Combina PDF digital, QR fiscal y OCR. Detecta conflictos entre QR y PDF y QR múltiples. Ya tiene **IVA por alícuota** con validación (`receipt_workflow.py`, `receipt_parse.py`).
- **Seguridad pensada.** Usuario de base sin privilegios, adjuntos cifrados, cookies estrictas, servidor solo local y segundo factor para el acceso remoto de la contadora.
- **Límites documentados con honestidad** en `app\SUPUESTOS_Y_LIMITACIONES.md`: qué no hace y qué falta validar con el contador.
- **Escenarios de aceptación con resultados esperados** (diciembre 2026 y enero 2027 ficticios) en `desarrollo\v1_3\Evaluacion contadora\`. Son ideales como tests de punta a punta.

## 5. Debilidades (por gravedad)

1. **El entorno no es reproducible.** Venv atado a otra PC, librerías copiadas a mano, `requirements.txt` desactualizado, ruta fija de PostgreSQL y secretos atados a DPAPI. Con `settings.py` así, `manage.py` y los tests no corren sin el almacén cifrado original.
2. **No hay control de versiones.** Las versiones son copias de carpetas (v0.x, v1_0 a v1_3, validacion) con código que fue divergiendo. Hay restos sueltos: `inbox_create_v2.html` e `inbox_create_corregido.html` en la raíz de `app`, `requirements_v04.txt`, READMEs de la v0.2 y v0.3.
3. **Dos circuitos contables conviven.** `financehub`, `purchases` y `treasury` de la v0.x siguen instalados junto a `administration` y `closing`, que son los nuevos. Hay que definir cuál es la fuente de verdad y retirar el resto.
4. **Operación sobredimensionada para mantener.** Tailscale, TOTP, bóvedas DPAPI, mutex de Windows y aprobación remota con vencimiento. Ese vencimiento era el 16/12/2026 a las 21:11, **así que ya expiró**. Mucho de esto es infraestructura de la demo, no del producto.
5. **Código denso en partes.** Usa one-liners con `;` y líneas largas (promedio de 80 caracteres en `closing/services.py`), lo que complica revisarlo.
6. **Huecos funcionales declarados:**
   - cheques de terceros, tarjetas, préstamos;
   - anulación o reverso de pagos contabilizados;
   - un pago aplicado a varias facturas;
   - cierre de ejercicio;
   - consulta al padrón de ARCA;
   - PDF escaneados (requieren carga manual);
   - percepciones y retenciones separadas en el plan de cuentas.
7. **Datos sensibles mezclados con el código.** `private\` tiene logs, TOTP, recuperación de la contadora, invitación de Tailscale y la base. Los `diagnosticos\` tienen el mail de la contadora y la URL remota. `postgresql\*.dump` puede tener datos reales.

## 6. Feedback de la contadora contra el código v1.3

| # | Pedido | Estado en v1.3 |
|---|---|---|
| 1 | "Invoice" → "Factura" | No encontré "Invoice" como texto visible en las plantillas de la v1.3. Puede estar en una pantalla vieja (`financehub`), en un título de pestaña o en un mensaje de JS. **Hace falta una captura** o recorrer la pantalla con ella. |
| 2 | Resaltar avisos importantes y el próximo paso | UX en `templates/administration/inbox_upload_v2.html`, `receipt_identity.html` y `receipt_report_v2.html` |
| 3 | Más resumido, letra más grande | Mismas plantillas + `static/css` |
| 4 | "Vto": ¿del CAE o del pago? | Hay un solo `due_date` ("Vencimiento"). El vencimiento del CAE no se guarda aparte, y el QR de ARCA no lo trae. Conviene separar los dos campos y etiquetarlos. |
| 5 | Autocompletar razón social y domicilio desde el CUIT | **No hay integración con el padrón de ARCA.** Hay dos opciones: (a) web service del padrón (`ws_sr_padron_a13`/`a5`), que requiere certificado digital de la empresa; (b) tomar los datos del encabezado del PDF cuando se adjunta. |
| 6 | Marcar los campos obligatorios; calcular el IVA al poner el neto | Ya existe el IVA por alícuota con validación, pero **no se autocompleta**. Se puede sugerir IVA = neto × alícuota (editable, sin forzar) y marcar con asterisco los campos `required`. Ojo con la Factura C (sin IVA) y con los comprobantes que tienen varias alícuotas. |

## 7. Plan recomendado

1. **Repo nuevo a partir de una copia** (no tocar los originales). Incluir `validacion_myanmar_v1_3\app\` y los scripts del lanzador. Usar el `.gitignore` de la sección 8.
2. **Que corra en tu PC:**
   - `settings.py` lee los secretos de `.env` en desarrollo, en lugar de DPAPI;
   - la ruta de PostgreSQL y los puertos se configuran por variable;
   - un `requirements.txt` real con las versiones que hoy vienen copiadas en los `*_runtime`;
   - quitar el control del nombre de carpeta.
3. **Correr la suite de tests** y dejar registrado el resultado como base de comparación.
4. **Base nueva** con `bootstrap_validation.py` (o `migrate` + `seed_myanmar`) y cargar los escenarios ficticios de diciembre y enero.
5. **Decidir el alcance:** qué hacer con `financehub` y los otros módulos de la v0.x, y si se mantienen Tailscale, el TOTP y el acceso desde iPhone o se simplifican.
6. Recién ahí, **el feedback de la contadora**, cada punto con su test.
