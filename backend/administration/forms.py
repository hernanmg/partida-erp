from decimal import Decimal
import uuid
from django import forms
from django.utils import timezone
from organization.models import Company, BusinessUnit, CostCenter
from suppliers.models import Supplier
from sales.models import Customer
from treasury.models import FinancialAccount
from accounting.models import Account
from .models import Document, Cheque, InboxItem
from .validation import cuit

class Dated(forms.Form):
    key=forms.UUIDField(widget=forms.HiddenInput,initial=uuid.uuid4)
    date=forms.DateField(label='Fecha',initial=timezone.localdate,widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))

class DocumentChoice(forms.ModelChoiceField):
    def label_from_instance(self,obj):
        return f'{obj.get_flow_display()} · {obj.party_name} · {obj} · {obj.currency} · Pendiente {obj.balance}'

class BankChoice(forms.ModelChoiceField):
    def label_from_instance(self,obj):
        return f'{obj.company.legal_name} · {obj.name} · {obj.currency}'

class Dimensions(Dated):
    unit=forms.ModelChoiceField(label='Unidad de negocio',queryset=BusinessUnit.objects.filter(active=True,company__active=True))
    center=forms.ModelChoiceField(label='Centro de costos',queryset=CostCenter.objects.filter(active=True,business_unit__active=True,business_unit__company__active=True))

class DocumentForm(Dimensions):
    flow=forms.ChoiceField(label='Circuito',choices=Document.FLOWS)
    document_type=forms.ChoiceField(label='Comprobante',choices=Document.TYPES)
    letter=forms.ChoiceField(label='Letra',choices=[(x,x) for x in 'ABCM'])
    supplier=forms.ModelChoiceField(label='Proveedor (compras)',queryset=Supplier.objects.filter(active=True),required=False)
    customer=forms.ModelChoiceField(label='Cliente (ventas)',queryset=Customer.objects.filter(active=True),required=False)
    point_of_sale=forms.IntegerField(label='Punto de venta',min_value=1,max_value=99999)
    number=forms.IntegerField(label='Número',min_value=1,max_value=99999999)
    due_date=forms.DateField(label='Vencimiento',widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))
    currency=forms.ChoiceField(label='Moneda',choices=[('ARS','Pesos'),('USD','Dólares')])
    exchange_rate=forms.DecimalField(label='Cotización ARS por unidad (1 para pesos)',initial=1,min_value=Decimal('0.000001'),max_digits=18,decimal_places=6)
    net=forms.DecimalField(label='Neto antes de descuento',max_digits=16,decimal_places=2,min_value=0)
    discount=forms.DecimalField(label='Descuento',initial=0,max_digits=16,decimal_places=2,min_value=0)
    vat=forms.DecimalField(label='IVA',initial=0,max_digits=16,decimal_places=2,min_value=0)
    taxes=forms.DecimalField(label='Otros impuestos',initial=0,max_digits=16,decimal_places=2,min_value=0)
    total=forms.DecimalField(label='Total',max_digits=16,decimal_places=2,min_value=Decimal('0.01'))
    issuer_cuit=forms.CharField(label='CUIT emisor')
    receiver_cuit=forms.CharField(label='CUIT receptor')
    related_document=forms.ModelChoiceField(label='Factura vinculada (obligatoria para notas)',queryset=Document.objects.filter(document_type='invoice'),required=False)
    notes_text=forms.CharField(label='Observaciones',widget=forms.Textarea,required=False)
    reviewed=forms.BooleanField(label='Revisé el comprobante, CUIT, tipo, importes, impuestos, moneda y vencimiento')
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['unit'].label_from_instance=lambda obj:f'{obj.company.legal_name} · CUIT {obj.company.cuit} · {obj.name}'
        companies=Company.objects.filter(active=True)
        if companies.count()==1:
            flow=self.initial.get('flow','purchase')
            self.initial.setdefault('receiver_cuit' if flow=='purchase' else 'issuer_cuit',companies.first().cuit)
    def clean(self):
        result=super().clean()
        flow=result.get('flow');party=result.get('supplier') if flow=='purchase' else result.get('customer')
        if not party: self.add_error('supplier' if flow=='purchase' else 'customer','Seleccione la contraparte.')
        result['party']=party
        return result
    def service_data(self):
        return {k:v for k,v in self.cleaned_data.items() if k not in ('supplier','customer')}

class SettlementForm(Dated):
    reference=forms.CharField(label='Referencia bancaria / recibo (obligatoria para transferencias)',max_length=120,required=False)
    document=DocumentChoice(label='Comprobante',queryset=Document.objects.exclude(document_type='credit'))
    account=BankChoice(label='Caja o banco',queryset=FinancialAccount.objects.filter(active=True))
    amount=forms.DecimalField(label='Capital aplicado al comprobante',max_digits=16,decimal_places=2,min_value=Decimal('0.01'))
    fees=forms.DecimalField(label='Comisiones en moneda de la cuenta',initial=0,max_digits=16,decimal_places=2,min_value=0)
    interest=forms.DecimalField(label='Intereses (pagos inmediatos)',initial=0,max_digits=16,decimal_places=2,min_value=0)
    exchange_rate=forms.DecimalField(label='Cotización al pago/cobro (1 en ARS)',initial=1,max_digits=18,decimal_places=6,min_value=Decimal('0.000001'))
    method=forms.ChoiceField(label='Medio',choices=[('cash','Efectivo'),('transfer','Transferencia'),*Cheque.TYPES])
    cheque_number=forms.CharField(label='Identificación de cheque / eCheq',required=False)
    cheque_due_date=forms.DateField(label='Vencimiento de cheque',required=False,widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))

class ClearingForm(Dated):
    cheque=forms.ModelChoiceField(label='Cheque a debitar',queryset=Cheque.objects.filter(status='delivered'))
    fees=forms.DecimalField(label='Comisiones',initial=0,max_digits=16,decimal_places=2,min_value=0)
    interest=forms.DecimalField(label='Intereses',initial=0,max_digits=16,decimal_places=2,min_value=0)
    exchange_rate=forms.DecimalField(label='Cotización al débito',initial=1,max_digits=18,decimal_places=6,min_value=Decimal('0.000001'))

class TransferForm(Dimensions):
    source=forms.ModelChoiceField(label='Cuenta origen',queryset=FinancialAccount.objects.filter(active=True))
    destination=forms.ModelChoiceField(label='Cuenta destino (misma empresa y moneda)',queryset=FinancialAccount.objects.filter(active=True))
    amount=forms.DecimalField(label='Importe transferido',max_digits=16,decimal_places=2,min_value=Decimal('0.01'))
    fees=forms.DecimalField(label='Comisiones',initial=0,max_digits=16,decimal_places=2,min_value=0)
    exchange_rate=forms.DecimalField(label='Cotización (1 en ARS)',initial=1,max_digits=18,decimal_places=6,min_value=Decimal('0.000001'))

class OpeningForm(Dimensions):
    account=forms.ModelChoiceField(label='Caja o banco',queryset=FinancialAccount.objects.filter(active=True))
    amount=forms.DecimalField(label='Fondos iniciales (demostración)',max_digits=16,decimal_places=2,min_value=Decimal('0.01'))
    exchange_rate=forms.DecimalField(label='Cotización (1 en ARS)',initial=1,max_digits=18,decimal_places=6,min_value=Decimal('0.000001'))

class AccountForm(forms.ModelForm):
    class Meta:
        model=Account
        fields=['code','name','account_type','parent','imputable','active']

class FinancialForm(forms.ModelForm):
    company=forms.ModelChoiceField(label='Empresa',queryset=Company.objects.filter(active=True))
    currency=forms.ChoiceField(label='Moneda',choices=[('ARS','Pesos'),('USD','Dólares')])
    class Meta:
        model=FinancialAccount
        fields=['company','name','account_type','bank_name','currency','overdraft_limit']
    def clean_overdraft_limit(self):
        value=self.cleaned_data['overdraft_limit']
        if value<0: raise forms.ValidationError('El descubierto autorizado no puede ser negativo.')
        return value

class SupplierForm(forms.ModelForm):
    class Meta:
        model=Supplier
        fields=['cuit','business_name','trade_name','tax_condition','address','phone','email','notes','active']
        labels={'email':'Correo electrónico','phone':'Teléfono','address':'Domicilio','active':'Activo'}
    def clean_cuit(self):
        from .receipt_workflow import supplier_by_cuit
        number = cuit(self.cleaned_data['cuit'])
        duplicate = supplier_by_cuit(number)
        if duplicate and duplicate.pk != self.instance.pk:
            raise forms.ValidationError('Ya existe un proveedor con ese CUIT.')
        return number

class CustomerForm(forms.ModelForm):
    class Meta:
        model=Customer
        fields=['business_name','cuit','email','phone','active']
        labels={'email':'Correo electrónico','phone':'Teléfono','address':'Domicilio','active':'Activo'}
    def clean_cuit(self): return cuit(self.cleaned_data['cuit'])

class UploadForm(forms.ModelForm):
    pdf_password=forms.CharField(label='Contraseña del PDF (solo si la requiere)',required=False,max_length=256,strip=False,widget=forms.PasswordInput(attrs={'autocomplete':'new-password'}))
    qr=forms.CharField(label='Contenido del QR',required=False,max_length=16384,widget=forms.Textarea(attrs={'rows':3,'placeholder':'Pegá el enlace fiscal o el contenido del QR','spellcheck':'false'}))
    class Meta:
        model=InboxItem
        fields=['file','qr','pdf_password']
        widgets={'file':forms.FileInput(attrs={'accept':'application/pdf,.pdf'})}
    def clean_qr(self):
        value=self.cleaned_data.get('qr','').strip()
        if value and not self.cleaned_data.get('file'):
            from .inbox import parse_qr
            parse_qr(value)
        return value
    def clean_file(self):
        file=self.cleaned_data.get('file')
        if file:
            from mobile.forms import file_type
            signature=file.read(48);file.seek(0)
            try:file_type(signature)
            except forms.ValidationError:raise forms.ValidationError('Adjunte un PDF válido o una imagen compatible de hasta 10 MB.')
            if file.size>10*1024*1024:
                raise forms.ValidationError('Adjunte un PDF válido de hasta 10 MB.')
            file.seek(0)
        return file
    def clean(self):
        values=super().clean()
        if not self.errors and not values.get('file') and not values.get('qr'): raise forms.ValidationError('Adjunte un PDF o un contenido QR.')
        return values

class PDFPasswordForm(forms.Form):
    pdf_password=forms.CharField(label='Contraseña del PDF',required=False,max_length=256,strip=False,widget=forms.PasswordInput(attrs={'autocomplete':'new-password'}))

class ReceiptSourceForm(forms.Form):
    receipt_source=forms.ChoiceField(choices=[('pdf','PDF'),('qr','QR')])
    receipt_reason=forms.CharField(max_length=240,min_length=5)

class ReceiptIdentityForm(forms.Form):
    company=forms.ModelChoiceField(label='Empresa para contrastar el receptor',queryset=Company.objects.filter(active=True),required=False)
    supplier=forms.ModelChoiceField(label='Proveedor para contrastar el emisor',queryset=Supplier.objects.filter(active=True),required=False)

class ManualForm(Dimensions):
    description=forms.CharField(label='Concepto',max_length=240)
class LineForm(forms.Form):
    account=forms.ModelChoiceField(label='Cuenta',queryset=Account.objects.filter(active=True,imputable=True))
    debit=forms.DecimalField(label='Debe',initial=0,max_digits=16,decimal_places=2,min_value=0)
    credit=forms.DecimalField(label='Haber',initial=0,max_digits=16,decimal_places=2,min_value=0)
Lines=forms.formset_factory(LineForm,extra=4,max_num=12,validate_max=True)
