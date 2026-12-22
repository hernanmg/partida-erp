from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404,redirect,render
from .forms import SupplierForm
from .models import Supplier
@login_required
def supplier_list(request):
 q=request.GET.get('q',''); qs=Supplier.objects.all()
 if q: qs=qs.filter(business_name__icontains=q)
 return render(request,'suppliers/list.html',{'suppliers':qs,'q':q})
@login_required
def supplier_create(request):
 form=SupplierForm(request.POST or None)
 if form.is_valid(): form.save(); return redirect('supplier_list')
 return render(request,'suppliers/form.html',{'form':form,'title':'Nuevo proveedor'})
@login_required
def supplier_edit(request,pk):
 obj=get_object_or_404(Supplier,pk=pk); form=SupplierForm(request.POST or None,instance=obj)
 if form.is_valid(): form.save(); return redirect('supplier_list')
 return render(request,'suppliers/form.html',{'form':form,'title':'Editar proveedor'})
