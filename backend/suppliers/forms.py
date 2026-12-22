from django import forms
from .models import Supplier
class SupplierForm(forms.ModelForm):
 class Meta:
  model=Supplier
  fields=['business_name','trade_name','cuit','tax_condition','email','phone','address','active']
  widgets={k:forms.TextInput(attrs={'class':'input'}) for k in ['business_name','trade_name','cuit','phone','address']}|{'tax_condition':forms.Select(attrs={'class':'input'}),'email':forms.EmailInput(attrs={'class':'input'})}
