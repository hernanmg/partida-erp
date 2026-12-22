from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.shortcuts import render, redirect, get_object_or_404
from .forms import AccountForm, JournalEntryForm, JournalLineFormSet
from .models import Account, JournalEntry, JournalLine

@login_required
def account_list(request):
    return render(request, "accounting/account_list.html", {"accounts": Account.objects.all()})

@login_required
def account_create(request):
    form = AccountForm(request.POST or None)
    if form.is_valid():
        form.save()
        return redirect("account_list")
    return render(request, "accounting/account_form.html", {"form": form})

@login_required
def journal_list(request):
    return render(request, "accounting/journal_list.html", {"entries": JournalEntry.objects.all()})
@login_required
def journal_detail(request, pk):
    entry = get_object_or_404(
        JournalEntry.objects.prefetch_related("lines__account"),
        pk=pk,
    )
    return render(
        request,
        "accounting/journal_detail.html",
        {"entry": entry},
    )
@login_required
def journal_create(request):
    entry = JournalEntry()
    form = JournalEntryForm(request.POST or None, instance=entry)
    formset = JournalLineFormSet(request.POST or None, instance=entry)
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        obj = form.save()
        formset.instance = obj
        formset.save()
        if not obj.balanced:
            obj.delete()
            messages.error(request, "El asiento no balancea. Debe y Haber deben ser iguales.")
        else:
            return redirect("journal_list")
    return render(request, "accounting/journal_form.html", {"form": form, "formset": formset})

@login_required
def trial_balance(request):
    rows = []
    for account in Account.objects.filter(imputable=True, active=True):
        totals = JournalLine.objects.filter(account=account, entry__posted=True).aggregate(
            debit=Sum("debit"), credit=Sum("credit")
        )
        debit = totals["debit"] or 0
        credit = totals["credit"] or 0
        balance = debit - credit
        if debit or credit:
            rows.append({"account": account, "debit": debit, "credit": credit, "balance": balance})
    return render(request, "accounting/trial_balance.html", {"rows": rows})
