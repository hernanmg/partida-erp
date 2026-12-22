from django import forms
from .models import FinancialAccount, TreasuryMovement

class FinancialAccountForm(forms.ModelForm):
    class Meta:
        model = FinancialAccount
        fields = ["name","account_type","bank_name","currency","active"]
        widgets = {
            "name": forms.TextInput(attrs={"class":"input"}),
            "account_type": forms.Select(attrs={"class":"input"}),
            "bank_name": forms.TextInput(attrs={"class":"input"}),
            "currency": forms.TextInput(attrs={"class":"input"}),
        }

class TreasuryMovementForm(forms.ModelForm):
    class Meta:
        model = TreasuryMovement
        fields = ["date","financial_account","movement_type","concept","amount","reference"]
        widgets = {
            "date": forms.DateInput(attrs={"class":"input","type":"date"}),
            "financial_account": forms.Select(attrs={"class":"input"}),
            "movement_type": forms.Select(attrs={"class":"input"}),
            "concept": forms.TextInput(attrs={"class":"input"}),
            "amount": forms.NumberInput(attrs={"class":"input","step":"0.01"}),
            "reference": forms.TextInput(attrs={"class":"input"}),
        }
