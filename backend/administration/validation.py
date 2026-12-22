from decimal import Decimal, InvalidOperation
from django.core.exceptions import ValidationError

def cuit(value):
    raw = str(value or '').strip()
    if any(not (x.isascii() and x.isdigit()) and x not in '- ' for x in raw):
        raise ValidationError('CUIT: use únicamente números y guiones.')
    digits = ''.join(x for x in raw if x.isdigit())
    if len(digits) != 11 or len(set(digits)) == 1:
        raise ValidationError('El CUIT debe tener once dígitos válidos.')
    expected = 11 - sum(int(a)*b for a,b in zip(digits[:10], [5,4,3,2,7,6,5,4,3,2])) % 11
    expected = 0 if expected == 11 else (9 if expected == 10 else expected)
    if int(digits[-1]) != expected:
        raise ValidationError('El dígito verificador del CUIT es incorrecto.')
    return digits

def money(value):
    try:
        value = Decimal(str(value))
        if not value.is_finite() or value != value.quantize(Decimal('.01')):
            raise ValueError()
        return value
    except (InvalidOperation, ValueError):
        raise ValidationError('Importe inválido: use hasta dos decimales.')

def dimensions(unit, center):
    if not unit or not center or not unit.active or not center.active or not unit.company.active:
        raise ValidationError('Seleccione empresa, unidad y centro activos.')
    if center.business_unit_id != unit.pk:
        raise ValidationError('El centro de costos debe pertenecer a la unidad seleccionada.')

def rate(currency, value):
    try:
        result = Decimal(str(value))
        if not result.is_finite() or result <= 0 or result > Decimal('1000000') or result != result.quantize(Decimal('.000001')):
            raise ValueError()
    except (ValueError, InvalidOperation):
        raise ValidationError('Cotización inválida.')
    if currency not in ('ARS','USD') or (currency == 'ARS' and result != 1):
        raise ValidationError('Moneda no soportada o cotización de ARS diferente de uno.')
    return result
