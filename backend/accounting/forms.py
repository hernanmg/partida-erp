from django import forms
from django.forms import inlineformset_factory
from .models import Account, JournalEntry, JournalLine

class AccountForm(forms.ModelForm):
    class Meta:
        model = Account
        fields = ["code", "name", "account_type", "parent", "imputable", "active"]
        widgets = {f: forms.TextInput(attrs={"class":"input"}) for f in ["code","name"]}
        widgets.update({
            "account_type": forms.Select(attrs={"class":"input"}),
            "parent": forms.Select(attrs={"class":"input"}),
        })

class JournalEntryForm(forms.ModelForm):
    class Meta:
        model = JournalEntry
        fields = ["date", "description", "reference", "posted"]
        widgets = {
            "date": forms.DateInput(attrs={"class":"input","type":"date"}),
            "description": forms.TextInput(attrs={"class":"input"}),
            "reference": forms.TextInput(attrs={"class":"input"}),
        }

JournalLineFormSet = inlineformset_factory(
    JournalEntry, JournalLine,
    fields=["account", "detail", "debit", "credit"],
    extra=4, can_delete=True,
    widgets={
        "account": forms.Select(attrs={"class":"input"}),
        "detail": forms.TextInput(attrs={"class":"input"}),
        "debit": forms.NumberInput(attrs={"class":"input","step":"0.01"}),
        "credit": forms.NumberInput(attrs={"class":"input","step":"0.01"}),
    }
)
