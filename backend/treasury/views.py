from django.contrib.auth.decorators import login_required
from django.db.models import Case, DecimalField, F, Sum, When
from django.shortcuts import redirect, render
from .forms import FinancialAccountForm, TreasuryMovementForm
from .models import FinancialAccount, TreasuryMovement

@login_required
def account_list(request):
    accounts = FinancialAccount.objects.all()
    rows = []
    for account in accounts:
        balance = account.movements.aggregate(
            value=Sum(Case(
                When(movement_type="income", then=F("amount")),
                default=-F("amount"), output_field=DecimalField()
            ))
        )["value"] or 0
        rows.append({"account": account, "balance": balance})
    return render(request, "treasury/account_list.html", {"rows": rows})

@login_required
def account_create(request):
    form = FinancialAccountForm(request.POST or None)
    if form.is_valid():
        form.save()
        return redirect("financial_account_list")
    return render(request, "treasury/account_form.html", {"form": form})

@login_required
def movement_list(request):
    return render(request, "treasury/movement_list.html", {"movements": TreasuryMovement.objects.select_related("financial_account")})

@login_required
def movement_create(request):
    form = TreasuryMovementForm(request.POST or None)
    if form.is_valid():
        form.save()
        return redirect("treasury_movement_list")
    return render(request, "treasury/movement_form.html", {"form": form})
