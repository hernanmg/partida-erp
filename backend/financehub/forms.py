from django import forms
from .models import IncomingInvoice,SupplierPayment
class IncomingInvoiceUploadForm(forms.ModelForm):
 class Meta:
  model=IncomingInvoice; fields=['file','qr_raw','source','sender_phone']; widgets={'file':forms.FileInput(attrs={'class':'input','accept':'.pdf,image/*'}),'qr_raw':forms.Textarea(attrs={'class':'input','rows':4,'placeholder':'Pegue aquí el enlace o contenido del QR'}),'source':forms.Select(attrs={'class':'input'}),'sender_phone':forms.TextInput(attrs={'class':'input'})}
class IncomingInvoiceReviewForm(forms.ModelForm):
 class Meta:
  model=IncomingInvoice; fields=['supplier','business_unit','cost_center','project','issue_date','invoice_type_code','point_of_sale','invoice_number','net_amount','vat_amount','other_taxes','total','due_date','expense_account_code']
  widgets={f:forms.Select(attrs={'class':'input'}) for f in ['supplier','business_unit','cost_center','project']}
  widgets.update({'issue_date':forms.DateInput(attrs={'class':'input','type':'date'}),'invoice_type_code':forms.NumberInput(attrs={'class':'input'}),'point_of_sale':forms.NumberInput(attrs={'class':'input'}),'invoice_number':forms.NumberInput(attrs={'class':'input'}),'net_amount':forms.NumberInput(attrs={'class':'input','step':'0.01'}),'vat_amount':forms.NumberInput(attrs={'class':'input','step':'0.01'}),'other_taxes':forms.NumberInput(attrs={'class':'input','step':'0.01'}),'total':forms.NumberInput(attrs={'class':'input','step':'0.01'}),'due_date':forms.DateInput(attrs={'class':'input','type':'date'}),'expense_account_code':forms.TextInput(attrs={'class':'input'})})
 def clean(self):
  d=super().clean(); u=d.get('business_unit'); c=d.get('cost_center'); p=d.get('project')
  if c and c.business_unit_id and u and c.business_unit_id!=u.id: self.add_error('cost_center','El centro no corresponde a la unidad.')
  if p and u and p.business_unit_id!=u.id: self.add_error('project','El proyecto no corresponde a la unidad.')
  return d
class SupplierPaymentForm(forms.ModelForm):
 class Meta:
  model=SupplierPayment; fields=['purchase_invoice','financial_account','date','amount','method','reference']; widgets={'purchase_invoice':forms.Select(attrs={'class':'input'}),'financial_account':forms.Select(attrs={'class':'input'}),'date':forms.DateInput(attrs={'class':'input','type':'date'}),'amount':forms.NumberInput(attrs={'class':'input','step':'0.01'}),'method':forms.TextInput(attrs={'class':'input'}),'reference':forms.TextInput(attrs={'class':'input'})}
