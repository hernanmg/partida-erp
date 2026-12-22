from django.contrib.auth.decorators import login_required
from django.db.models import Sum,Case,When,F,DecimalField
from django.shortcuts import render
from purchases.models import PurchaseInvoice
from sales.models import SalesInvoice
from treasury.models import TreasuryMovement
from organization.models import BusinessUnit
@login_required
def dashboard(request):
 pt=PurchaseInvoice.objects.aggregate(v=Sum("total"))["v"] or 0; st=SalesInvoice.objects.aggregate(v=Sum("total"))["v"] or 0
 tb=TreasuryMovement.objects.aggregate(v=Sum(Case(When(movement_type="income",then=F("amount")),default=-F("amount"),output_field=DecimalField())))["v"] or 0
 rows=[]
 for u in BusinessUnit.objects.filter(active=True):
  p=PurchaseInvoice.objects.filter(business_unit=u).aggregate(v=Sum("total"))["v"] or 0; s=SalesInvoice.objects.filter(business_unit=u).aggregate(v=Sum("total"))["v"] or 0; rows.append({"unit":u,"purchases":p,"sales":s,"result":s-p})
 return render(request,"core/dashboard.html",{"purchases_total":pt,"sales_total":st,"treasury_balance":tb,"unit_rows":rows})
