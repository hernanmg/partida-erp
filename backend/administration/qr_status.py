"""Local QR pipeline diagnostics. Never opens fiscal URLs or logs payloads."""
from django.core.exceptions import ValidationError
from .inbox import parse_qr, qr_data


def inspect_codes(codes, detection=None):
    detection = detection or {}
    valid = {}; errors = []; decoded = list(dict.fromkeys(codes))
    for raw in decoded:
        try:
            values = parse_qr(raw)
            valid[str(sorted(values.items()))] = (raw, values)
        except ValidationError as exc:
            errors.extend(exc.messages)
        except Exception:
            errors.append('El QR se decodificó, pero su URL o contenido no tiene formato fiscal compatible.')
    detected = bool(decoded or detection.get('detected'))
    stage = 'validated' if len(valid)==1 else 'conflict' if len(valid)>1 else 'fiscal' if decoded else 'decode' if detected else 'detection'
    messages = {
        'validated':'QR detectado, decodificado y con datos fiscales compatibles. Revisá los datos: esta lectura no verifica el CAE ante ARCA.',
        'conflict':'Se leyeron QR de comprobantes distintos. Cargá una factura por archivo o recortá la imagen.',
        'fiscal':'Se leyó un QR, pero no se pudieron validar sus datos fiscales. ' + (' '.join(dict.fromkeys(errors)) if errors else ''),
        'decode':'Se detectó un posible QR, pero no se pudo decodificar. Probá el PDF original o una imagen más nítida.',
        'detection':'No se detectó un QR legible. Probá el PDF original, una imagen completa o una foto con el QR más cerca.'}
    steps = [dict(label='Detección',value='Detectado' if detected else 'No detectado'),
        dict(label='Decodificación',value='Contenido leído' if decoded else 'Sin contenido legible'),
        dict(label='Datos fiscales',value='Compatibles · revisar' if len(valid)==1 else 'Requieren revisión' if detected else 'Pendientes')]
    return dict(stage=stage,message=messages[stage],detected=detected,decoded=len(decoded),validated=len(valid),steps=steps), valid
