import uuid
from django import forms
from administration.inbox import parse_qr

def file_type(data):
    if data.startswith(b'%PDF-'):return ('application/pdf','.pdf')
    if data.startswith(b'\x89PNG\r\n\x1a\n'):return ('image/png','.png')
    if data.startswith(b'\xff\xd8\xff'):return ('image/jpeg','.jpg')
    if data[:4]==b'RIFF' and data[8:12]==b'WEBP':return ('image/webp','.webp')
    if data[4:8]==b'ftyp' and any(brand in data[8:48] for brand in (b'heic',b'heix',b'hevc',b'hevx',b'mif1',b'msf1')):return ('image/heic','.heic')
    raise forms.ValidationError('Elegí un PDF o una foto JPG, PNG, WebP o HEIC válida.')

class ReceiptUploadForm(forms.Form):
    receipt_key=forms.UUIDField(initial=uuid.uuid4,widget=forms.HiddenInput)
    file=forms.FileField(label='Factura PDF o foto',required=False,widget=forms.FileInput(attrs={'accept':'application/pdf,image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif'}))
    qr=forms.CharField(label='Contenido QR (opcional)',required=False,max_length=16384,widget=forms.Textarea(attrs={'rows':3}))
    pdf_password=forms.CharField(label='Contraseña legítima del PDF (opcional)',required=False,max_length=256,strip=False,widget=forms.PasswordInput(attrs={'autocomplete':'new-password'}))
    origin=forms.ChoiceField(choices=[('desktop','Archivo'),('mobile','Archivo del celular'),('camera','Cámara'),('qr','QR')],initial='desktop',widget=forms.HiddenInput)
    def clean_file(self):
        upload=self.cleaned_data.get('file')
        if upload:
            if upload.size>10*1024*1024:raise forms.ValidationError('El archivo supera 10 MB. Elegí una copia más pequeña.')
            signature=upload.read(48);upload.seek(0);file_type(signature)
        return upload
    def clean_qr(self):
        raw=self.cleaned_data.get('qr','').strip()
        if raw and not self.cleaned_data.get('file'):
            parse_qr(raw)
        return raw
    def clean(self):
        data=super().clean()
        if not self.errors and not data.get('file') and not data.get('qr'):raise forms.ValidationError('Adjuntá una factura o leé su QR para continuar.')
        return data
