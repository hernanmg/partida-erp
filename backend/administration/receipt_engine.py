"""Local PDF/text/table/OCR/QR engine; invoked in a bounded separate process."""
from pathlib import Path
import io,re,hashlib
from contextlib import closing
import pypdfium2 as pdfium
import pdfplumber
from PIL import Image,ImageOps
from pillow_heif import register_heif_opener
register_heif_opener()
import zxingcpp
from .receipt_parse import parse_records
from .pdf_suggestions import normalized
from .receipt_parse import number

RUNTIME=Path(__file__).resolve().parents[2]/'receipt_runtime'

def item_discount_column(page,index):
    """Continue an explicit monetary discount column below an unruled item table."""
    words=page.extract_words(x_tolerance=2,y_tolerance=3)
    for table in page.find_tables():
        rows=table.extract()
        for row_index,row in enumerate(rows):
            for column,label in enumerate(row):
                label=normalized(str(label or ''))
                if not ('IMP' in label and 'BONIF' in label):continue
                box=table.rows[row_index].cells[column]
                if not box:continue
                stops=[w['top'] for w in words if w['top']>box[3]+5 and normalized(w['text']).startswith('SUBTOTAL:')]
                if not stops:continue
                bottom=min(stops)-2
                if bottom<=box[3]+2:continue
                content=page.crop((box[0],box[3]+1,box[2],bottom)).extract_text(x_tolerance=2,y_tolerance=3) or ''
                vals=[]
                for line in content.splitlines():
                    try:vals.append(number(line.strip()))
                    except Exception:
                        if line.strip():vals=[];break
                if vals:return {'rows':[['Descuento']]+[[val] for val in vals],'page':index+1,'source':'Columna de descuentos PDF'}
    return None

def read_qrs(image, diagnostic=None):
    if image.width*image.height>32_000_000:raise ValueError('La imagen supera los 32 megapíxeles. Recortá el QR o elegí una copia más pequeña.')
    image=ImageOps.exif_transpose(image).convert('RGB')
    found={}; diagnostic = diagnostic if diagnostic is not None else {}
    def fiscal_found():
        return any('/fe/qr' in raw.lower() or '"tipoCmp"' in raw for raw in found)
    def scan(view):
        for code in zxingcpp.read_barcodes(view,formats=zxingcpp.BarcodeFormat.QRCode,try_rotate=True,try_downscale=True,try_invert=True,text_mode=zxingcpp.TextMode.Plain,return_errors=True):
            diagnostic['detected']=True
            if code.valid and 0<len(code.text)<=16384:found[code.text]=code.text
    scan(image)
    if not fiscal_found():
        scan(ImageOps.autocontrast(ImageOps.grayscale(image)))
    if not fiscal_found() and max(image.size)>1000:
        w,h=image.size
        for box in [(0,h//3,w,h),(0,0,w*2//3,h*2//3),(w//3,0,w,h*2//3),(0,h//3,w*2//3,h),(w//3,h//3,w,h)]:
            with image.crop(box) as crop: scan(crop)
    if not fiscal_found() and max(image.size)<1200:
        with image.resize((image.width*2,image.height*2),Image.Resampling.NEAREST) as enlarged:scan(enlarged)
    image.close()
    diagnostic['decoded']=len(found)
    return list(found)

def image_qrs(data):
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in ('PNG','JPEG','WEBP','HEIF','HEIC'):raise ValueError('Usá una imagen PNG, JPG o WebP.')
            diagnostic={}
            codes=read_qrs(image,diagnostic)
            return {'qr_codes':codes,'qr_detection':diagnostic}
    except Image.DecompressionBombError:raise ValueError('La imagen es demasiado grande. Recortá el QR.')
    except (OSError,ValueError) as exc:raise ValueError('No se pudo leer la imagen. Usá una copia PNG, JPG o WebP válida.') from exc

def rows_from_pdfium(page,index):
    with closing(page.get_textpage()) as tp:
        if tp.count_chars()>60000:raise ValueError('La página tiene demasiado texto para lectura automática.')
        chars=[]
        for i in range(tp.count_chars()):
            ch=tp.get_text_range(i,1)
            if not ch or not ch.strip():continue
            left,bottom,right,top=tp.get_charbox(i)
            if top>bottom:chars.append((left,bottom,right,top,ch))
    groups=[]
    for char in sorted(chars,key=lambda x:-(x[1]+x[3])/2):
        center=(char[1]+char[3])/2
        group=next((g for g in groups[-3:] if abs(g['center']-center)<max(2,(char[3]-char[1])*.4)),None)
        if group:group['chars'].append(char)
        else:groups.append({'center':center,'chars':[char]})
    records=[]
    for group in groups:
        text='';previous=None
        for char in sorted(group['chars'],key=lambda x:x[0]):
            gap=char[0]-previous[2] if previous else 0
            if previous and gap>max(1.3,(char[3]-char[1])*.22):text+=' '
            text+=char[4];previous=char
        if text.strip():records.append(dict(text=text.strip(),page=index+1,source='PDF texto',confidence=100))
    return records

def ocr(image,index):
    import tesserocr
    best=[];bestscore=-1
    with tesserocr.PyTessBaseAPI(path=str(RUNTIME/'tessdata'),lang='spa+eng',psm=tesserocr.PSM.AUTO) as api:
        for angle in (0,90,180,270):
            rotated=image if angle==0 else image.rotate(angle,expand=True,fillcolor='white')
            api.SetImage(rotated);api.SetSourceResolution(216);api.Recognize()
            iterator=api.GetIterator();rows=[]
            if iterator:
                while True:
                    try:text=(iterator.GetUTF8Text(tesserocr.RIL.TEXTLINE) or '').strip()
                    except RuntimeError:break # Tesseract returns an empty iterator for blank pages.
                    if text:rows.append(dict(text=text,page=index+1,source='OCR local',confidence=round(iterator.Confidence(tesserocr.RIL.TEXTLINE),1),box=iterator.BoundingBox(tesserocr.RIL.TEXTLINE)))
                    if not iterator.Next(tesserocr.RIL.TEXTLINE):break
            content=normalized(' '.join(row['text'] for row in rows))
            score=sum(content.count(key) for key in ('CUIT','FACTURA','TOTAL','IVA','FECHA','NETO','TRIBUTOS'))
            vertical=sum((row['box'][3]-row['box'][1])>(row['box'][2]-row['box'][0])*1.5 and len(row['text'])>10 for row in rows)
            score-=vertical*4
            if score>bestscore:best=rows;bestscore=score
            if score>=5 and not vertical:break
    # Align OCR blocks by vertical position so tax tables retain their columns.
    groups=[]
    for row in sorted(best,key=lambda r:r['box'][1]):
        box=row['box'];center=(box[1]+box[3])/2
        group=next((g for g in groups[-4:] if abs(g['center']-center)<max(6,(box[3]-box[1])*.45)),None)
        if group:group['rows'].append(row)
        else:groups.append({'center':center,'rows':[row]})
    aligned=[]
    for group in groups:
        parts=sorted(group['rows'],key=lambda r:r['box'][0])
        aligned.append(dict(text=' '.join(r['text'] for r in parts),page=index+1,source='OCR local',confidence=min(r['confidence'] for r in parts)))
    return aligned

def ocr_tax_tables(records,index):
    tables=[]
    for i,record in enumerate(records):
        header=normalized(record['text'])
        if not ('ALIC' in header and 'BASE' in header and 'IVA' in header):continue
        rows=[['Alicuota','Base imponible','Importe IVA']]
        for row in records[i+1:i+10]:
            match=re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*%\s+([\d.,]+)\s+([\d.,]+)\s*',row['text'])
            if match:rows.append(list(match.groups()))
            elif len(rows)>1:break
        if len(rows)>1:tables.append(dict(rows=rows,page=index+1,source='Tabla OCR local'))
    return tables

def read_pdf(path,password=''):
    from io import BytesIO
    data = path if isinstance(path, bytes) else Path(path).read_bytes()
    if not data.startswith(b'%PDF-'):
        return read_image(data)
    path = data
    result={'values':{},'fields':{},'issues':[],'vat_breakdown':[],'qr_codes':[],'qr_detection':{},'pages':[],'table_count':0,'status':'ok'}
    try:doc=pdfium.PdfDocument(path,password=password or None)
    except pdfium.PdfiumError as exc:
        if exc.err_code==4:
            result.update(status='password_required',issues=[dict(code='password',severity='warning',field='',text='Contraseña incorrecta o requerida. Ingresá la contraseña legítima del PDF.' if password else 'Este PDF requiere una contraseña para abrirse.')]);return result
        raise ValueError('El PDF está dañado o su formato no es compatible. Probá una copia accesible.') from exc
    records=[];tables=[];fingerprints=set();qrs=[]
    with doc:
        if len(doc)>10:raise ValueError('El PDF supera las 10 páginas admitidas. Cargá un comprobante por archivo.')
        plumber=None
        try:plumber=pdfplumber.open(BytesIO(path),password=password or '',unicode_norm='NFKC')
        except Exception:pass # PDFium may still read repaired/owner-encrypted files.
        try:
            for index in range(len(doc)):
                with closing(doc[index]) as page:
                    if page.get_width()*page.get_height()*9>32_000_000:raise ValueError('La página es demasiado grande. Usá una copia de tamaño A4 o similar.')
                    # pdfplumber keeps decimal punctuation and joins positioned glyphs.
                    # Raw character-row grouping can split punctuation on its baseline.
                    text=''
                    if plumber:
                        try:text=plumber.pages[index].extract_text(x_tolerance=2,y_tolerance=3) or ''
                        except Exception:pass
                    if not text:
                        with closing(page.get_textpage()) as tp:text=tp.get_text_bounded()
                    page_rows=[dict(text=line,page=index+1,source='PDF texto',confidence=100) for line in text.splitlines() if line.strip()]
                    canonical=re.sub(r'ORIGINAL|DUPLICADO|TRIPLICADO|PAG\.?\s*\d+\s*/\s*\d+','',normalized(' '.join(r['text'] for r in page_rows)))
                    fingerprint=hashlib.sha256(canonical.encode()).hexdigest()
                    duplicate_text=len(canonical)>100 and fingerprint in fingerprints
                    fingerprints.add(fingerprint)
                    bitmap=page.render(scale=3);image=bitmap.to_pil().copy();bitmap.close()
                    page_codes=read_qrs(image,result['qr_detection'])
                    # A promotional QR must not hide a fiscal QR in another embedded image.
                    for obj in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]):
                        try:
                            size=obj.get_px_size()
                            if size[0]*size[1]>32_000_000:continue
                            embedded=obj.get_bitmap();native=embedded.to_pil().copy();embedded.close()
                            page_codes.extend(read_qrs(native,result['qr_detection']));native.close()
                        except Exception:continue
                    if not any('/fe/qr' in code.lower() for code in page_codes):
                        scale=min(4.5,(32_000_000/(page.get_width()*page.get_height()))**.5)
                        if scale>3:
                            sharper=page.render(scale=scale)
                            try:
                                with sharper.to_pil().copy() as native:page_codes.extend(read_qrs(native,result['qr_detection']))
                            finally:sharper.close()
                    qrs.extend(page_codes)
                    if duplicate_text:
                        image.close();continue
                    usable=len(' '.join(r['text'] for r in page_rows))>=70 and '\ufffd' not in ' '.join(r['text'] for r in page_rows)[:80]
                    if len(page_rows)<=8 and not re.search(r'NETO|SUB\s*TOTAL|IMPORTE\s+TOTAL',normalized(' '.join(r['text'] for r in page_rows))):usable=False
                    if not usable:
                        page_rows=ocr(image,index)
                        tables.extend(ocr_tax_tables(page_rows,index))
                        result['pages'].append({'page':index+1,'method':'OCR local'})
                    else:result['pages'].append({'page':index+1,'method':'Texto y posición'})
                    records.extend(page_rows)
                    if plumber and usable:
                        p=plumber.pages[index]
                        discount_column=item_discount_column(p,index)
                        if discount_column:tables.append(discount_column)
                        # Border-based tables; text-based fallback for unruled invoices.
                        for mode in ({},{'vertical_strategy':'text','horizontal_strategy':'text','min_words_vertical':2,'min_words_horizontal':1}):
                            try:
                                found=p.extract_tables(table_settings=mode)
                                if found:
                                    tables.extend({'rows':table,'page':index+1,'source':'Tabla PDF'} for table in found if len(table)>1)
                            except Exception:continue
                    image.close()
        finally:
            if plumber:plumber.close()
    if sum(len(r['text']) for r in records)>200000:raise ValueError('El documento contiene demasiado texto. Cargá un comprobante por archivo.')
    if not records and not qrs:raise ValueError('El escaneo no contiene texto ni un QR legible. Probá una copia de mejor calidad.')
    parsed=parse_records(records,tables);result.update(parsed)
    result['qr_codes']=list(dict.fromkeys(qrs));result['table_count']=len(tables)
    if any(p['method']=='OCR local' for p in result['pages']):
        result['issues'].append(dict(code='ocr_review',severity='info',field='',text='Lectura por OCR: contrastá los datos con el original.'))
    return result

def read_image(data):
    with Image.open(io.BytesIO(data)) as opened:
        if opened.width*opened.height>32_000_000:raise ValueError('La foto supera los 32 megapíxeles. Elegí una copia más pequeña.')
        if opened.format not in ('PNG','JPEG','WEBP','HEIF','HEIC'):raise ValueError('Formato de fotografía no compatible.')
        image=ImageOps.exif_transpose(opened).convert('RGB')
        diagnostic={}
        codes=read_qrs(image,diagnostic)
        scale=min(1,2800/max(image.size))
        if scale<1:image=image.resize((round(image.width*scale),round(image.height*scale)))
        records=ocr(image,0)
        if not records and not codes:raise ValueError('No se encontró texto ni QR legible. Probá con más luz y encuadrá toda la factura.')
        tables=ocr_tax_tables(records,0);result=parse_records(records,tables)
        result.update(status='ok',qr_codes=codes,qr_detection=diagnostic,pages=[{'page':1,'method':'OCR local · fotografía'}],table_count=len(tables))
        result['issues'].append(dict(code='ocr_review',severity='info',field='',text='Foto interpretada por OCR: contrastá los datos con el original.'))
        return result
