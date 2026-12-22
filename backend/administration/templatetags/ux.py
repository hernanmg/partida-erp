from datetime import date,datetime
from decimal import Decimal,InvalidOperation
from django import template
from django.utils.html import format_html

register=template.Library()

@register.filter
def money(value):
    try:
        value=Decimal(str(value))
        return f'{value:,.2f}'.replace(',','_').replace('.',',').replace('_','.')
    except (InvalidOperation,ValueError,TypeError): return '—'

@register.filter
def at(values,index):
    try: return values[index]
    except (IndexError,TypeError): return ''

@register.simple_tag
def cell(value,header=''):
    if isinstance(value,bool):
        return format_html('<span class="status {}">{}</span>','success' if value else 'neutral','Sí' if value else 'No')
    if isinstance(value,(date,datetime)):
        return value.strftime('%d/%m/%Y %H:%M' if isinstance(value,datetime) else '%d/%m/%Y')
    if isinstance(value,Decimal) or header in ('Debe','Haber','Saldo','Debe ARS','Haber ARS','Saldo del período','Capital','Capital aplicado','Comisiones','Intereses','Importe firmado'):
        return format_html('<span class="amount {}">{}</span>','negative' if isinstance(value,(int,Decimal)) and value<0 else '',money(value))
    if value=='Contabilizado': return format_html('<span class="status success">{}</span>',value)
    if value=='Pendiente de revisión': return format_html('<span class="status warning">{}</span>',value)
    if header=='Referencia única': return format_html('<span class="reference-cell">{}</span>',value)
    if value is None or value=='': return '—'
    return str(value)

@register.inclusion_tag('administration/form_fields.html')
def form_sections(form):
    sections=[];used=set()
    specs=[('Organización y fecha',['date','unit','center','company']),
           ('Datos del comprobante',['flow','document_type','letter','point_of_sale','number','due_date','related_document']),
           ('Contraparte',['supplier','customer','issuer_cuit','receiver_cuit']),
           ('Aplicación y medio',['document','account','source','destination','cheque','method','reference','cheque_number','cheque_due_date']),
           ('Importes y moneda',['currency','exchange_rate','net','discount','vat','taxes','total','amount','fees','interest']),
           ('Datos generales',['business_name','trade_name','cuit','tax_condition','email','phone','address','name','bank_name','overdraft_limit','code','account_type','parent','imputable','active','description']),
           ('Detalle fiscal (bases después del descuento)',['exempt','untaxed','vat_perception','national','gross_income','municipal','internal','other'] + [name for i in range(6) for name in (f'vat_base_{i}',f'vat_value_{i}')]),
           ('Archivo y lectura',['file','qr']),('Revisión final',['notes_text','correction_reason','reviewed'])]
    for title,names in specs:
        fields=[form[name] for name in names if name in form.fields and not form[name].is_hidden]
        if fields:
            sections.append(dict(title=title,fields=fields));used.update(f.name for f in fields)
    remaining=[f for f in form.visible_fields() if f.name not in used]
    if remaining: sections.append(dict(title='Otros datos',fields=remaining))
    return dict(sections=sections)

@register.simple_tag
def icon(name):
    paths={
        'grid':'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
        'scan':'M8 3H3v5 M16 3h5v5 M3 16v5h5 M21 16v5h-5 M7 12h10',
        'inbox':'M4 4h16v16H4z M8 9l4 4 4-4 M12 6v7 M8 17h8',
        'outbox':'M4 4h16v16H4z M8 10l4-4 4 4 M12 6v8 M8 17h8',
        'arrows':'M3 7h17l-4-4 M21 17H4l4 4',
        'wallet':'M3 5h17v15H3z M3 8h17 M15 12h6v5h-6z',
        'building':'M5 21V3h14v18 M3 21h18 M9 7h1 M14 7h1 M9 11h1 M14 11h1 M10 21v-5h4v5',
        'users':'M16 21v-3a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v3 M17 4a4 4 0 0 1 0 8 M21 21v-3a4 4 0 0 0-3-4 M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
        'book':'M3 4h7l2 2 2-2h7v16h-7l-2 1-2-1H3z M12 6v15',
        'chart':'M4 3v18h17 M8 16v-4 M13 16V8 M18 16V5',
        'list':'M8 6h13 M8 12h13 M8 18h13 M3 6h1 M3 12h1 M3 18h1',
        'route':'M6 3v13a5 5 0 0 0 10 0V8 M3 6l3-3 3 3 M13 11l3-3 3 3',
        'arrow':'M5 12h14 M14 7l5 5-5 5',
    }
    return format_html('<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="{}"/></svg>',paths.get(name,paths['grid']))
