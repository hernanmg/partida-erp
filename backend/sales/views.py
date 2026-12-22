from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect,render
from .forms import CustomerForm,SalesInvoiceForm
from .models import Customer,SalesInvoice
@login_required
def customer_list(request): return render(request,"sales/customer_list.html",{"customers":Customer.objects.all()})
@login_required
def customer_create(request):
 f=CustomerForm(request.POST or None)
 if f.is_valid(): f.save(); return redirect("customer_list")
 return render(request,"sales/form.html",{"form":f,"title":"Nuevo cliente"})
@login_required
def invoice_list(request): return render(request,"sales/invoice_list.html",{"invoices":SalesInvoice.objects.select_related("customer","business_unit","cost_center")})
@login_required
def invoice_create(request):
 f=SalesInvoiceForm(request.POST or None)
 if f.is_valid(): f.save(); return redirect("sales_invoice_list")
 return render(request,"sales/form.html",{"form":f,"title":"Nueva venta"})
