from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect,render
from .forms import PurchaseInvoiceForm
from .models import PurchaseInvoice
@login_required
def invoice_list(request): return render(request,'purchases/list.html',{'invoices':PurchaseInvoice.objects.select_related('supplier').all()})
@login_required
def invoice_create(request):
 form=PurchaseInvoiceForm(request.POST or None)
 if form.is_valid(): form.save(); return redirect('purchase_list')
 return render(request,'purchases/form.html',{'form':form})
