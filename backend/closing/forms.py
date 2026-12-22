from django import forms
from organization.models import Company,CostCenter
from treasury.models import FinancialAccount
from accounting.models import Account
from administration.models import Document,Movement
from .models import Period,BankFormat,TaxAdjustment

class StartForm(forms.Form):
    company=forms.ModelChoiceField(label='Empresa',queryset=Company.objects.filter(active=True))
    month=forms.DateField(label='Mes contable',widget=forms.DateInput(attrs={'type':'date'}),help_text='Seleccione el primer día del mes.')
    technical_opening=forms.DecimalField(label='Saldo técnico anterior (ARS)',min_value=0,decimal_places=2)
    freely_available_opening=forms.DecimalField(label='Saldo de libre disponibilidad anterior (ARS)',min_value=0,decimal_places=2)
    def clean_month(self):
        day=self.cleaned_data['month']
        if day.day!=1:raise forms.ValidationError('Seleccione el primer día del mes.')
        return day

class FiscalForm(forms.Form):
    exempt=forms.DecimalField(label='Neto exento',min_value=0,decimal_places=2)
    untaxed=forms.DecimalField(label='Neto no gravado',min_value=0,decimal_places=2)
    computable=forms.DecimalField(label='IVA crédito fiscal computable (cero para ventas)',min_value=0,decimal_places=2)
    source=forms.CharField(label='Evidencia y criterio de clasificación',max_length=240)
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        for key,label in [('vat_perception','Percepción IVA'),('national','Otros impuestos nacionales'),('gross_income','Ingresos Brutos'),('municipal','Municipales'),('internal','Internos'),('other','Otros tributos')]:self.fields[key]=forms.DecimalField(label=label,min_value=0,decimal_places=2)

class VATLineForm(forms.Form):
    rate=forms.ChoiceField(label='Alícuota',choices=[('','Seleccionar'),('0','0 %'),('2.5','2,5 %'),('5','5 %'),('10.5','10,5 %'),('21','21 %'),('27','27 %')])
    net=forms.DecimalField(label='Neto gravado después de descuentos',min_value=0,decimal_places=2)
    vat=forms.DecimalField(label='IVA discriminado',min_value=0,decimal_places=2)
VATFormSet=forms.formset_factory(VATLineForm,extra=2,max_num=6,validate_max=True,absolute_max=6,can_delete=True)

class AdjustmentForm(forms.Form):
    kind=forms.ChoiceField(label='Concepto',choices=TaxAdjustment._meta.get_field('kind').choices)
    day=forms.DateField(label='Fecha del certificado / ajuste',widget=forms.DateInput(attrs={'type':'date'}))
    amount=forms.DecimalField(label='Importe ARS',min_value=0.01,decimal_places=2)
    reference=forms.CharField(label='Certificado o referencia única',max_length=160)
    reason=forms.CharField(label='Fundamento y evidencia',max_length=240)

class OfficialForm(forms.Form):
    flow=forms.ChoiceField(label='Libro',choices=Document.FLOWS)
    file=forms.FileField(label='Archivo de conciliación ARCA (CSV / XLSX)')
    separator=forms.ChoiceField(label='Separador decimal',choices=[(',','Coma'),('.','Punto')])
    no_activity=forms.BooleanField(label='Confirmo que este libro no tuvo operaciones en el período',required=False)

class BankImportForm(forms.Form):
    account=forms.ModelChoiceField(label='Cuenta bancaria',queryset=FinancialAccount.objects.filter(active=True,account_type='bank'))
    format=forms.ModelChoiceField(label='Formato del extracto',queryset=BankFormat.objects.all())
    start=forms.DateField(label='Desde',widget=forms.DateInput(attrs={'type':'date'}))
    end=forms.DateField(label='Hasta',widget=forms.DateInput(attrs={'type':'date'}))
    opening=forms.DecimalField(label='Saldo inicial en moneda de la cuenta',decimal_places=2)
    closing=forms.DecimalField(label='Saldo final en moneda de la cuenta',decimal_places=2)
    file=forms.FileField(label='Extracto CSV, XLSX o PDF con tabla')
    no_activity=forms.BooleanField(label='Confirmo que la cuenta no tuvo movimientos en el intervalo',required=False)

class FormatForm(forms.ModelForm):
    class Meta:
        model=BankFormat;fields=['name','decimal_separator','date_format','description']
        labels={'name':'Nombre del banco / formato','mapping':'Columnas del archivo','decimal_separator':'Separador decimal','date_format':'Formato de fecha','description':'Descripción'}
    def clean(self):
        data=super().clean()
        if data.get('decimal_separator') not in (',','.'):self.add_error('decimal_separator','Use coma o punto.')
        return data
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        for key,label in [('date','Fecha'),('reference','Referencia'),('concept','Concepto'),('debit','Débito'),('credit','Crédito'),('balance','Saldo')]:self.fields['column_'+key]=forms.CharField(label='Columna de '+label,initial=label,max_length=100)
        self.fields['date_format']=forms.ChoiceField(label='Formato de fecha',choices=[('%d/%m/%Y','Día/mes/año'),('%Y-%m-%d','Año-mes-día'),('%d-%m-%Y','Día-mes-año')])
    def save(self,commit=True):
        obj=super().save(commit=False);obj.mapping={key:self.cleaned_data['column_'+key] for key in ('date','reference','concept','debit','credit','balance')}
        if commit:obj.save()
        return obj

class ProposalForm(forms.Form):
    counterpart=forms.ModelChoiceField(label='Contrapartida contable',queryset=Account.objects.filter(active=True,imputable=True).exclude(code__startswith='1.1.10.'))
    center=forms.ModelChoiceField(label='Centro de costo',queryset=CostCenter.objects.filter(active=True,business_unit__active=True,business_unit__company__active=True))
    exchange_rate=forms.DecimalField(label='Cotización ARS por unidad',min_value=0.000001,decimal_places=6,initial=1)
    reason=forms.CharField(label='Motivo y respaldo del ajuste',max_length=240)
    confirmed=forms.BooleanField(label='Revisé que este movimiento no está registrado y que su contrapartida corresponde. Este ajuste no incorpora crédito fiscal de IVA.')
