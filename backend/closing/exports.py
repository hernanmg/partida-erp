import io,json,zipfile
from decimal import Decimal
from xml.sax.saxutils import escape
from django.http import HttpResponse
from django.core.exceptions import ValidationError
from . import services as s

HEADERS=['Fecha','Comprobante','Contraparte','CUIT emisor','CUIT receptor','Unidad','Moneda','Cotización','Neto gravado','Exento','No gravado','IVA','CF computable','Otros tributos','Total','Asiento','Revisión']

def book_rows(period,flow):
    rows=[]
    for d,f in s.position(period)['rows']:
        if d.flow!=flow:continue
        sign=-1 if d.document_type=='credit' else 1
        rows.append([d.operation.date,str(d),d.party_name,d.issuer_cuit,d.receiver_cuit,d.operation.business_unit.name,d.currency,d.exchange_rate,sum((s.money(x['net']) for x in f.vat_lines),s.ZERO)*sign if f else None,f.exempt*sign if f else None,f.untaxed*sign if f else None,d.vat*sign,f.computable*sign if f else None,d.taxes*sign,d.total*sign,d.operation.journal_id,'Revisado' if f else 'Pendiente'])
    return rows

def spreadsheet(sheets):
    from openpyxl import Workbook
    from openpyxl.styles import Font,PatternFill,Alignment
    from openpyxl.utils import get_column_letter
    wb=Workbook();wb.remove(wb.active)
    for name,headers,rows in sheets:
        ws=wb.create_sheet(name);ws.append(headers)
        for row in rows:
            # Formula injection is blocked even when untrusted business names begin with = or @.
            ws.append(["'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for v in row])
        ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
        for c in ws[1]:c.font=Font(bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor='236E6A')
        for col in ws.columns:
            width=min(40,max(14,max(len(str(c.value or '')) for c in col[:60])+2));ws.column_dimensions[get_column_letter(col[0].column)].width=width
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value,(Decimal,float)):cell.number_format='#,##0.00'
        ws.sheet_properties.pageSetUpPr.fitToPage=True
    data=io.BytesIO();wb.save(data);return data.getvalue()

def pdf_report(title,sections):
    from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,PageBreak
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape,A4
    out=io.BytesIO();styles=getSampleStyleSheet();story=[Paragraph(escape(title),styles['Title']),Paragraph('IA ERP 1.3 - DEMOSTRACIÓN. Papel de trabajo para revisión profesional. No es una declaración jurada.',styles['Normal']),Spacer(1,16)]
    for heading,headers,rows in sections:
        story.extend([Paragraph(escape(heading),styles['Heading2']),Spacer(1,6)])
        table_data=[[Paragraph(escape(str(v)),styles['Normal']) for v in headers]]
        for row in rows:table_data.append([Paragraph(escape('Pendiente' if v is None else str(v)),styles['Normal']) for v in row])
        table=Table(table_data,colWidths=[770/len(headers)]*len(headers),repeatRows=1,hAlign='LEFT')
        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#dcece9')),('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,0),.6,colors.HexColor('#287b78')),('BOTTOMPADDING',(0,0),(-1,-1),7),('TOPPADDING',(0,0),(-1,-1),7)]))
        story.extend([table,Spacer(1,14)])
    def footer(canvas,doc):
        canvas.setFont('Helvetica',8);canvas.drawString(34,20,'Myanmar SAS - Datos ficticios - IA ERP Administrativo 1.3');canvas.drawRightString(806,20,str(doc.page))
    SimpleDocTemplate(out,pagesize=landscape(A4),rightMargin=34,leftMargin=34,topMargin=30,bottomMargin=34).build(story,onFirstPage=footer,onLaterPages=footer)
    return out.getvalue()

def response(data,mime,name):
    result=HttpResponse(data,content_type=mime);result['Content-Disposition']=f'attachment; filename="{name}"';result['Cache-Control']='no-store, private';return result

def integer(value,width):
    value=int(value)
    if value<0 or len(str(value))>width:raise ValidationError('Un campo supera el ancho admitido por ARCA.')
    return str(value).zfill(width)
def amount(value):return integer(s.money(value)*100,15)
def text(value,width):
    clean=' '.join(str(value).split())
    try:clean.encode('cp1252')
    except UnicodeEncodeError:raise ValidationError('Una denominación contiene caracteres incompatibles con ANSI.')
    if len(clean)>width:clean=clean[:width]
    return clean.ljust(width)

def official_files(period):
    work=s.position(period)
    if work['pending']:raise ValidationError('Complete las aperturas y saldos antes de exportar archivos ARCA.')
    if period.state not in ('approved','closed'):raise ValidationError('La exportación ARCA requiere revisión y aprobación del período.')
    files={k:[] for k in ('COMPRAS_CBTE','COMPRAS_ALICUOTAS','VENTAS_CBTE','VENTAS_ALICUOTAS')}
    for d,f in work['rows']:
        # Only ordinary A/M fully discriminated domestic transactions are verified in this release.
        if d.letter not in ('A','M') or not f.vat_lines or f.exempt or f.untaxed:raise ValidationError('Exportación verificada para comprobantes ordinarios A/M gravados. B/C, exentos, no gravados y regímenes especiales requieren un adaptador fiscal validado.')
        code=int(s.identity(d).split('|')[2]);prefix=integer(code,3)+integer(d.point_of_sale,5)+integer(d.number,20)
        party=d.issuer_cuit if d.flow=='purchase' else d.receiver_cuit
        taxes={k:s.money(v) for k,v in f.taxes.items()};currency={'ARS':'PES','USD':'DOL'}[d.currency]
        fx=integer(d.exchange_rate*1000000,10);count=integer(len(f.vat_lines),1)
        if d.flow=='purchase':
            line=d.operation.date.strftime('%Y%m%d')+prefix+' '*16+'80'+integer(party,20)+text(d.party_name,30)+amount(d.total)+amount(f.untaxed)+amount(f.exempt)+''.join(amount(taxes[k]) for k in ('vat_perception','national','gross_income','municipal','internal'))+currency+fx+count+'0'+amount(f.computable)+amount(taxes['other'])+'0'*11+' '*30+amount(0)
            expected=325;book='COMPRAS'
        else:
            if taxes['vat_perception']:raise ValidationError('La percepción IVA en ventas requiere clasificación específica antes de exportar.')
            line=d.operation.date.strftime('%Y%m%d')+prefix+integer(d.number,20)+'80'+integer(party,20)+text(d.party_name,30)+amount(d.total)+amount(f.untaxed)+amount(0)+amount(f.exempt)+''.join(amount(taxes[k]) for k in ('national','gross_income','municipal','internal'))+currency+fx+count+'0'+amount(taxes['other'])+d.due_date.strftime('%Y%m%d')
            expected=266;book='VENTAS'
        if len(line.encode('cp1252'))!=expected:raise ValidationError('El diseño del archivo no cumple el ancho oficial. Exportación bloqueada.')
        files[book+'_CBTE'].append(line)
        for row in f.vat_lines:
            vat=prefix+('80'+integer(party,20) if book=='COMPRAS' else '')+amount(row['net'])+s.RATES[Decimal(row['rate'])]+amount(row['vat'])
            if len(vat)!=(84 if book=='COMPRAS' else 62):raise ValidationError('Ancho de alícuotas incompatible.')
            files[book+'_ALICUOTAS'].append(vat)
    return {f'LIBRO_IVA_DIGITAL_{name}.txt':(('\r\n'.join(lines)+'\r\n') if lines else '').encode('cp1252') for name,lines in files.items()}

def export_period(period,kind):
    work=s.position(period);name=period.month.strftime('%Y-%m');result=work['result']
    labels={'debit':'Débito fiscal','credit':'Crédito computable','technical_due':'Saldo técnico a ingresar','technical_carry':'Saldo técnico a favor','direct_credits':'Créditos de libre disponibilidad','payable':'Importe preliminar a ingresar','free_carry':'Saldo de libre disponibilidad a favor'}
    if kind=='xlsx':
        sheets=[('IVA Compras',HEADERS,book_rows(period,'purchase')),('IVA Ventas',HEADERS,book_rows(period,'sale')),('Posición preliminar',['Concepto','ARS'],[(labels[k],v) for k,v in result.items()]),('Pendientes',['Control'],[(x,) for x in work['pending']]),('Unidades',['Unidad','Compras ARS','Ventas ARS'],[(k,v['purchase'],v['sale']) for k,v in work['units'].items()])]
        return response(spreadsheet(sheets),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',f'IVA_{name}.xlsx')
    if kind=='pdf':
        sections=[('Posición preliminar (ARS)',['Concepto','Importe'],[(labels[k],v) for k,v in result.items()])]
        for flow,label in [('purchase','Libro IVA Compras'),('sale','Libro IVA Ventas')]:sections.append((label,['Fecha','Comprobante','Contraparte','Moneda','Total','IVA','CF','Revisión'],[[row[i] for i in (0,1,2,6,14,11,12,16)] for row in book_rows(period,flow)]))
        sections.append(('Pendientes de revisión',['Control'],[(x,) for x in work['pending']]));return response(pdf_report('IVA mensual '+name,sections),'application/pdf',f'IVA_{name}.pdf')
    if kind=='arca':
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
            for filename,data in official_files(period).items():z.writestr(filename,data)
            z.writestr('LEER.txt','Datos ficticios. Archivos en ANSI/CP1252, importes en moneda original del comprobante. No presentar sin aceptación profesional. Alcance: operaciones ordinarias A/M gravadas. No incluye DJ F2051 ni certificados SIRE/SICORE.')
        return response(out.getvalue(),'application/zip',f'IVA_ARCA_{name}.zip')
    raise ValidationError('Formato de informe desconocido.')

def export_bank(statement,kind):
    report=s.bank_report(statement);headers=['Fecha','Referencia','Concepto','Importe','Saldo','Estado','Movimiento ERP','Conciliado por']
    rows=[]
    for line in statement.lines.select_related('match__actor'):
        match=getattr(line,'match',None);rows.append([line.date,line.reference,line.concept,line.amount,line.balance,'Conciliado' if match else 'Pendiente',match.movement_id if match else None,match.actor.username if match else ''])
    summaries=[['Saldo inicial extracto',statement.opening],['Saldo final extracto',statement.closing],['Saldo de tesorería',report['book']],['Diferencia',report['difference']],['Partidas bancarias pendientes',len(report['pending'])],['Movimientos ERP pendientes',len(report['missing'])]]
    if kind=='xlsx':return response(spreadsheet([('Conciliación',headers,rows),('Control',['Concepto','Valor'],summaries)]),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',f'conciliacion_{statement.pk}.xlsx')
    if kind=='pdf':return response(pdf_report('Conciliación - '+statement.account.name,[('Control',['Concepto','Valor'],summaries),('Movimientos',headers,rows)]),'application/pdf',f'conciliacion_{statement.pk}.pdf')
    raise ValidationError('Formato desconocido.')
