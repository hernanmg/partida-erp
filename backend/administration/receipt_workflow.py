"""Draft data, supplier selection and review evidence for the receipt form."""
import json
import uuid
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction
from django.db.models import Value
from django.db.models.functions import Replace

from suppliers.models import Supplier
from .forms import DocumentForm, SupplierForm
from .models import InboxItem, ReceiptRevision
from .validation import cuit


RATES = ('0', '2.5', '5', '10.5', '21', '27')
TAX_FIELDS = {
    'vat_perception': 'Percepción IVA', 'national': 'Otros nacionales',
    'gross_income': 'Percepción IIBB', 'municipal': 'Municipales',
    'internal': 'Impuestos internos', 'other': 'Otros tributos',
}


def decimal_field(label):
    return forms.DecimalField(label=label, required=False, min_value=0,
                              max_digits=16, decimal_places=2)


class ReceiptForm(DocumentForm):
    draft_revision = forms.IntegerField(required=False, min_value=0, widget=forms.HiddenInput)
    correction_reason = forms.CharField(label='Motivo de corrección de la lectura',
                                        required=False, min_length=5, max_length=240)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        supplier = self.fields['supplier']
        supplier.queryset = Supplier.objects.filter(active=True).order_by('business_name', 'pk')
        supplier.label_from_instance = lambda item: ' · '.join(
            part for part in (item.business_name, item.trade_name, item.cuit) if part)
        self.fields['exempt'] = decimal_field('Neto exento')
        self.fields['untaxed'] = decimal_field('Neto no gravado')
        for key, label in TAX_FIELDS.items():
            self.fields[key] = decimal_field(label)
        for index, rate in enumerate(RATES):
            label = rate.replace('.', ',') + ' %'
            self.fields[f'vat_base_{index}'] = decimal_field('Neto gravado ' + label)
            self.fields[f'vat_value_{index}'] = decimal_field('IVA ' + label)

    def service_data(self):
        return {k: v for k, v in super().service_data().items()
                if k in DocumentForm.base_fields or k == 'party'}

    def breakdown(self):
        data = self.cleaned_data
        zero = Decimal(0)
        return {
            'exempt': str(data.get('exempt') or zero), 'untaxed': str(data.get('untaxed') or zero),
            'taxes': {key: str(data.get(key) or zero) for key in TAX_FIELDS},
            'vat_lines': [
                {'rate': rate, 'net': str(data[f'vat_base_{index}']), 'vat': str(data[f'vat_value_{index}'])}
                for index, rate in enumerate(RATES) if data.get(f'vat_base_{index}') is not None
            ],
        }

    def clean(self):
        data = super().clean()
        detail_names = self.fields.keys() - DocumentForm.base_fields.keys() - {'draft_revision', 'correction_reason'}
        if not any(data.get(name) is not None for name in detail_names):
            self.has_breakdown = False
            return data
        self.has_breakdown = True
        from .services import base
        for index, rate in enumerate(RATES):
            net, vat = data.get(f'vat_base_{index}'), data.get(f'vat_value_{index}')
            if net is None and vat is None:
                continue
            if net is None or vat is None:
                self.add_error(f'vat_value_{index}', 'Completá el neto y el IVA de esta alícuota.')
            elif abs(base(net * Decimal(rate) / 100) - vat) > Decimal('.01'):
                self.add_error(f'vat_value_{index}', 'El IVA no coincide con la base de esta alícuota.')
        if self.errors:
            return data
        detail = self.breakdown()
        if data['letter'] == 'C' and detail['vat_lines']:
            self.add_error(None, 'Para comprobante C, consigná el importe en no gravado, sin IVA discriminado.')
        if sum((Decimal(row['net']) for row in detail['vat_lines']), Decimal(0)) + Decimal(detail['exempt']) + Decimal(detail['untaxed']) != data['net'] - data['discount']:
            self.add_error('net', 'El desglose de netos, exentos y no gravados debe sumar el neto menos el descuento.')
        if sum((Decimal(row['vat']) for row in detail['vat_lines']), Decimal(0)) != data['vat']:
            self.add_error('vat', 'El IVA debe coincidir con la suma del IVA por alícuota.')
        if sum(map(Decimal, detail['taxes'].values())) != data['taxes']:
            self.add_error('taxes', 'Las percepciones y tributos desglosados deben sumar el total de otros impuestos.')
        return data


def supplier_by_cuit(value):
    try:
        number = cuit(value)
    except ValidationError:
        return None
    return Supplier.objects.annotate(
        normalized_cuit=Replace(Replace('cuit', Value('-'), Value('')), Value(' '), Value('')),
    ).filter(normalized_cuit=number).order_by('-active', 'pk').first()


def supplier_fields(data=None, issuer=None):
    return SupplierForm(data, prefix='new_supplier', initial={'cuit': issuer, 'active': True})


def create_supplier(form, user):
    if supplier_by_cuit(form.data.get('new_supplier-cuit')):
        return None
    if not form.is_valid():
        return None
    try:
        from .supplier_pages import save_supplier
        return save_supplier(form, user, channel='invoice')
    except IntegrityError:
        if not supplier_by_cuit(form.cleaned_data['cuit']):
            raise
    return None


def initial_values(item, initial):
    if not item:
        return initial
    reading = item.suggestions.get('initial', {})
    initial = {**initial, **reading}
    # Prefill the detail only if the proposals reconcile. Partial evidence
    # stays visible in the reader report and can be completed manually.
    rows = item.suggestions.get('vat_breakdown', [])
    parts = item.suggestions.get('net_breakdown', {})
    rated = all(row.get('base') is not None and row.get('rate') in RATES for row in rows)
    unique_rates = len({row.get('rate') for row in rows}) == len(rows)
    totals_known = all(reading.get(name) is not None for name in ('net', 'discount', 'vat', 'taxes'))
    if rated and unique_rates and totals_known and (rows or parts):
        total_net = sum(Decimal(row['base']) for row in rows) + sum(map(Decimal, parts.values()))
        total_vat = sum(Decimal(row['amount']) for row in rows)
        if (total_net == Decimal(reading['net']) - Decimal(reading['discount'])
                and total_vat == Decimal(reading['vat']) and Decimal(reading['taxes']) == 0):
            initial.update(parts)
            for row in rows:
                index = RATES.index(row['rate'])
                initial[f'vat_base_{index}'] = row['base']
                initial[f'vat_value_{index}'] = row['amount']
    supplier = supplier_by_cuit(reading.get('issuer_cuit'))
    if supplier and supplier.active:
        initial.setdefault('supplier', supplier.pk)
    return {**initial, **item.draft.get('values', {}), 'draft_revision': item.draft.get('revision', 0)}


def revision(item, user, action, payload):
    return ReceiptRevision.objects.create(
        inbox=item, actor=user, action=action,
        payload=json.loads(json.dumps(payload, cls=DjangoJSONEncoder)),
    )


def preserve_reading(item, user):
    if item.suggestions and not item.revisions.filter(action='reading').exists():
        revision(item, user, 'reading', item.suggestions)


def check_revision(item, data):
    current = item.draft.get('revision', 0)
    submitted = str(data.get('draft_revision') or '0')
    if submitted != str(current):
        raise ValidationError('El borrador cambió en otra pestaña o por otro usuario. Volvé a abrirlo antes de guardar.')


def save_draft(item, user, form, *, supplier=None, action='draft'):
    if item is None:
        item = InboxItem.objects.create(created_by=user)
    preserve_reading(item, user)
    values = {name: str(form.data.get(name, ''))[:4000] for name in form.fields
              if name not in ('reviewed', 'draft_revision')}
    try:
        values['key'] = str(uuid.UUID(values['key']))
    except ValueError:
        values['key'] = str(uuid.uuid4())
    if supplier:
        values['supplier'] = str(supplier.pk)
        if not values.get('issuer_cuit'):
            values['issuer_cuit'] = supplier.cuit
    item.draft = {'values': values, 'revision': item.draft.get('revision', 0) + 1}
    revision(item, user, action, item.draft)
    item.save(update_fields=['draft'])
    return item


def preserve_confirmation(item, user, form):
    preserve_reading(item, user)
    values = {k: getattr(v, 'pk', v) for k, v in form.cleaned_data.items()
              if k != 'party'}
    payload = {'values': values}
    if form.has_breakdown:
        payload['fiscal_breakdown'] = form.breakdown()
    revision(item, user, 'confirmed', payload)
