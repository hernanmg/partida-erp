# Plan: API de carga y revisión de comprobantes (primera pantalla en React)

Alcance: el circuito que probó la contadora. Subir PDF/imagen o leer el QR, revisar los datos propuestos, crear el proveedor si falta, guardar el borrador y confirmar el comprobante. Esta pantalla define la arquitectura completa (API, autenticación, formularios complejos, cámara). Las demás se migran con el mismo patrón.

Requisito previo: Pedido 01 terminado (el sistema corre y la suite pasa).

## 1. Cómo funciona hoy (v1.3)

| Paso | Ruta actual | Código |
|---|---|---|
| Bandeja de pendientes | `revision/` | `presentation.inbox_list` |
| Subir PDF / QR | `revision/nueva/` | `views.inbox_create` → `receipt_preview.analyze_bytes` |
| Decodificar QR leído por cámara | `revision/leer-qr/` (ya responde JSON) | `views.inbox_decode_qr` → `qr_status.inspect_codes` |
| Ver PDF original | `revision/pdf/<id>/` | `views.inbox_file` |
| Revisar, guardar borrador, confirmar | `revision/<inbox_id>/` | `views.document_create` + `receipt_workflow.ReceiptForm`, `save_draft`, `preserve_confirmation`, `create_supplier` |
| Verificación de prueba (sin registrar) | `revision/prueba/<token>/` | `receipt_preview_views` |
| Proveedores | `proveedores/…` | `supplier_pages.directory` |

Modelos clave:
- `InboxItem`: archivo, QR, `suggestions`, `draft`, `warnings`.
- `Document`: inmutable una vez creado.
- `Operation`: clave de idempotencia y asiento asociado.

**Problema central:** las validaciones viven en `ReceiptForm.clean()`, que es un formulario de Django atado a HTML. Por ejemplo, la fórmula del total, el IVA por alícuota y la consistencia entre unidad, centro de costo y proyecto. Antes de exponer la API, esas reglas tienen que pasar a una capa de servicios.

## 2. Diseño

### Capas
```
React  →  API (DRF: serializers + views delgadas)  →  servicios (reglas de negocio)  →  modelos
                                                          ↑
                         las vistas HTML actuales también llaman acá durante la transición
```
- **`administration/receipts/services.py`**: funciones puras de negocio, por ejemplo `analizar(archivo, qr)`, `validar(datos)`, `guardar_borrador(item, datos, usuario)` y `confirmar(item, datos, usuario, clave_idempotencia)`. Reciben y devuelven estructuras simples, sin `request` ni formularios.
- **Las vistas HTML actuales se refactorizan para llamar a esos servicios.** Así las dos interfaces conviven sin duplicar reglas, y los tests existentes cubren el refactor.
- **API en `api/v1/`** con Django REST Framework. El contrato se genera con `drf-spectacular` (OpenAPI) y desde ahí sale el cliente TypeScript.

### Endpoints

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/api/v1/me/` | Usuario, permisos y empresa activa (el front arma el menú con esto) |
| GET | `/api/v1/catalogos/` | Unidades de negocio, centros de costo, proyectos, tipos de comprobante, letras, monedas, alícuotas de IVA, condiciones fiscales |
| GET | `/api/v1/recepcion/` | Bandeja: lista paginada de `InboxItem` con estado |
| POST | `/api/v1/recepcion/` | Subir archivo (multipart) o QR. Devuelve el ítem con los datos propuestos |
| POST | `/api/v1/recepcion/qr/decodificar/` | Equivale al actual `inbox_decode_qr` |
| GET | `/api/v1/recepcion/{id}/` | Detalle: sugerencias con su origen (QR, PDF, OCR, inferido) y confianza, conflictos, avisos, borrador |
| GET | `/api/v1/recepcion/{id}/archivo/` | PDF original (descifrado en el servidor) |
| POST | `/api/v1/recepcion/{id}/validar/` | Valida sin guardar. Devuelve errores por campo y valores calculados (por ejemplo, IVA sugerido por alícuota) |
| PUT | `/api/v1/recepcion/{id}/borrador/` | Guarda el borrador. Control de concurrencia con `draft_revision`, como hoy |
| POST | `/api/v1/recepcion/{id}/confirmar/` | Registra el comprobante y el asiento. Header `Idempotency-Key` obligatorio. Devuelve el `Document` creado |
| GET | `/api/v1/proveedores/?cuit=` | Buscar proveedor por CUIT |
| POST | `/api/v1/proveedores/` | Alta mínima (CUIT, razón social, condición fiscal, domicilio) |
| GET | `/api/v1/documentos/{id}/` | Comprobante registrado (solo lectura) |

### Contrato de errores (uno solo, para todo)
```json
{
  "codigo": "validacion",
  "mensaje": "Revisá los campos marcados.",
  "campos": { "vat_value_0": ["El IVA no coincide con la base de esta alícuota."] },
  "avisos": [ { "codigo": "qr_recovered", "texto": "…", "severidad": "info" } ]
}
```
Los mensajes siguen en español rioplatense y salen del back, igual que ahora.

### Montos
- **Siempre como string decimal** en el JSON (`"12100.00"`), nunca como number de JavaScript, para evitar errores de redondeo con float.
- El front muestra el valor formateado, pero no hace cálculos contables. El IVA sugerido lo calcula el back en `/validar/`.

### Autenticación y seguridad
- **Sesión de Django + CSRF**, con React servido desde el mismo origen: en producción el build lo sirve Django o waitress; en desarrollo, el proxy de Vite. Sin JWT en el navegador.
- Endpoints `/api/v1/auth/login/`, `logout/` y `csrf/`. El TOTP de la contadora sigue igual, con el mismo flujo en dos pasos.
- **Permisos:** los mismos `has_perm` de hoy (`administration.add_document`, etc.), como clases de permiso de DRF. Toda consulta se filtra por la empresa del usuario.
- Límite de tamaño de subida (12 MB) y validación de tipo, igual que ahora.

## 3. Pedidos de la contadora que entran en esta pantalla

| # | Pedido | Dónde se resuelve |
|---|---|---|
| 1 | "Invoice" → "Factura" | Front: todo texto visible en español. El back devuelve los `label` de los `choices`, que ya están en español. |
| 2 | Resaltar avisos importantes y el próximo paso | Front: avisos por severidad y un botón principal único por paso |
| 3 | Más resumido, letra más grande | Front: diseño por pasos (archivo → datos → imputación → confirmar), tipografía de 16 px como base |
| 4 | Vto. del CAE o del pago | Back: campo nuevo `cae_due_date`, separado de `due_date` ("Vencimiento de pago"), con migración. Front: dos etiquetas distintas. |
| 5 | Autocompletar el proveedor | Etapa 1: completar desde los datos del PDF (razón social y domicilio, si están). Etapa 2, aparte: padrón ARCA, que requiere certificado. |
| 6 | Campos obligatorios; IVA automático | Back: `/validar/` devuelve el IVA sugerido por alícuota y la lista de campos obligatorios. Front: asterisco y validación en vivo. El valor sigue siendo editable y la Factura C no lleva IVA. |

## 4. Front (React) para esta pantalla

- **Stack:**
  - Vite, React y TypeScript;
  - TanStack Query para hablar con la API;
  - react-hook-form + zod para los formularios;
  - shadcn/ui (o Mantine) como librería de componentes;
  - el cliente generado desde el OpenAPI.
- **Pantallas:**
  - Bandeja.
  - Nueva recepción: subir archivo, cámara QR (jsQR o BarcodeDetector) o pegar el QR.
  - Revisión en pasos, con el PDF a la izquierda y los datos a la derecha.
  - Confirmación.
- **Convivencia:** el menú del front viejo enlaza a la pantalla nueva. Cuando la contadora la apruebe, se retira la vieja.

## 5. Orden de trabajo (cada paso, un PR con tests)

1. Extraer los servicios de `ReceiptForm` y `views.document_create`, y hacer que las vistas actuales los usen. **Los tests existentes tienen que seguir pasando sin cambios.**
2. Instalar DRF y drf-spectacular. Armar la autenticación por sesión, `/me/` y `/catalogos/`. Tests de permisos.
3. Endpoints de recepción, validación, borrador y confirmación. Tests:
   - idempotencia: confirmar dos veces da un solo comprobante;
   - concurrencia del borrador;
   - permisos y filtrado por empresa.
4. Proveedores por CUIT.
5. Campo `cae_due_date` con su migración (pedido 4).
6. Crear `frontend/` con Vite y el cliente generado. Primero login y bandeja.
7. Pantalla de revisión completa y luego cámara QR.
8. Probar con los escenarios de `docs/evaluacion-contadora/` y hacer la sesión de prueba con la contadora.

## 6. Fuera de alcance (por ahora)

Pagos, cobros, tesorería, cierre, informes, maestros completos, stock, padrón ARCA y despliegue productivo. Se migran después, con el mismo patrón.
