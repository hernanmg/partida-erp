from django import forms
from .models import PurchaseInvoice
class PurchaseInvoiceForm(forms.ModelForm):
 class Meta:
  model=PurchaseInvoice
  fields=["business_unit","cost_center","project","supplier","invoice_type","point_of_sale","invoice_number","issue_date","due_date","net_amount","vat_amount","other_taxes","total","paid_amount","qr_data","notes"]
  widgets={f:forms.Select(attrs={"class":"input"}) for f in ["business_unit","cost_center","project","supplier"]}
  widgets.update({"invoice_type":forms.TextInput(attrs={"class":"input"}),"point_of_sale":forms.NumberInput(attrs={"class":"input"}),"invoice_number":forms.NumberInput(attrs={"class":"input"}),"issue_date":forms.DateInput(attrs={"class":"input","type":"date"}),"due_date":forms.DateInput(attrs={"class":"input","type":"date"}),"net_amount":forms.NumberInput(attrs={"class":"input","step":"0.01"}),"vat_amount":forms.NumberInput(attrs={"class":"input","step":"0.01"}),"other_taxes":forms.NumberInput(attrs={"class":"input","step":"0.01"}),"total":forms.NumberInput(attrs={"class":"input","step":"0.01"}),"paid_amount":forms.NumberInput(attrs={"class":"input","step":"0.01"}),"qr_data":forms.Textarea(attrs={"class":"input","rows":3}),"notes":forms.Textarea(attrs={"class":"input","rows":3})})
 def clean(self):
  c=super().clean(); u=c.get("business_unit"); cc=c.get("cost_center"); p=c.get("project")
  if cc and cc.business_unit and u and cc.business_unit_id!=u.id: self.add_error("cost_center","El centro no pertenece a la unidad seleccionada.")
  if p and u and p.business_unit_id!=u.id: self.add_error("project","El proyecto no pertenece a la unidad seleccionada.")
  if abs(((c.get("net_amount") or 0)+(c.get("vat_amount") or 0)+(c.get("other_taxes") or 0))-(c.get("total") or 0))>0.01: self.add_error("total","El total debe coincidir con neto + IVA + otros impuestos.")
  return c
