from django import forms
from .models import Customer,SalesInvoice
class CustomerForm(forms.ModelForm):
 class Meta:
  model=Customer; fields=["business_name","cuit","email","phone","active"]
  widgets={"business_name":forms.TextInput(attrs={"class":"input"}),"cuit":forms.TextInput(attrs={"class":"input"}),"email":forms.EmailInput(attrs={"class":"input"}),"phone":forms.TextInput(attrs={"class":"input"})}
class SalesInvoiceForm(forms.ModelForm):
 class Meta:
  model=SalesInvoice; fields=["business_unit","cost_center","project","customer","invoice_type","point_of_sale","invoice_number","issue_date","due_date","net_amount","vat_amount","other_taxes","total","collected_amount","notes"]
  widgets={f:forms.Select(attrs={"class":"input"}) for f in ["business_unit","cost_center","project","customer"]}
  widgets.update({"invoice_type":forms.TextInput(attrs={"class":"input"}),"point_of_sale":forms.NumberInput(attrs={"class":"input"}),"invoice_number":forms.NumberInput(attrs={"class":"input"}),"issue_date":forms.DateInput(attrs={"class":"input","type":"date"}),"due_date":forms.DateInput(attrs={"class":"input","type":"date"}),"net_amount":forms.NumberInput(attrs={"class":"input","step":"0.01"}),"vat_amount":forms.NumberInput(attrs={"class":"input","step":"0.01"}),"other_taxes":forms.NumberInput(attrs={"class":"input","step":"0.01"}),"total":forms.NumberInput(attrs={"class":"input","step":"0.01"}),"collected_amount":forms.NumberInput(attrs={"class":"input","step":"0.01"}),"notes":forms.Textarea(attrs={"class":"input","rows":3})})
