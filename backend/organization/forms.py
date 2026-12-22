from django import forms
from .models import BusinessUnit,CostCenter,Project
class BusinessUnitForm(forms.ModelForm):
 class Meta:
  model=BusinessUnit; fields=["company","name","code","description","active"]
  widgets={"company":forms.Select(attrs={"class":"input"}),"name":forms.TextInput(attrs={"class":"input"}),"code":forms.TextInput(attrs={"class":"input"}),"description":forms.TextInput(attrs={"class":"input"})}
class CostCenterForm(forms.ModelForm):
 class Meta:
  model=CostCenter; fields=["business_unit","name","code","active"]
  widgets={"business_unit":forms.Select(attrs={"class":"input"}),"name":forms.TextInput(attrs={"class":"input"}),"code":forms.TextInput(attrs={"class":"input"})}
class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = [
            "business_unit",
            "customer",
            "name",
            "code",
            "active",
        ]
        widgets = {
            "business_unit": forms.Select(attrs={"class": "input"}),
            "customer": forms.Select(attrs={"class": "input"}),
            "name": forms.TextInput(attrs={"class": "input"}),
            "code": forms.TextInput(attrs={"class": "input"}),
        }