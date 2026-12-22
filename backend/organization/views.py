from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect,render
from .forms import BusinessUnitForm,CostCenterForm,ProjectForm
from .models import BusinessUnit,CostCenter,Project
@login_required
def structure(request): return render(request,"organization/structure.html",{"units":BusinessUnit.objects.all(),"cost_centers":CostCenter.objects.select_related("business_unit"),"projects":Project.objects.select_related("business_unit")})
@login_required
def unit_create(request):
 f=BusinessUnitForm(request.POST or None)
 if f.is_valid(): f.save(); return redirect("organization_structure")
 return render(request,"organization/form.html",{"form":f,"title":"Nueva unidad de negocio"})
@login_required
def cost_center_create(request):
 f=CostCenterForm(request.POST or None)
 if f.is_valid(): f.save(); return redirect("organization_structure")
 return render(request,"organization/form.html",{"form":f,"title":"Nuevo centro de costos"})
@login_required
def project_create(request):
 f=ProjectForm(request.POST or None)
 if f.is_valid(): f.save(); return redirect("organization_structure")
 return render(request,"organization/form.html",{"form":f,"title":"Nuevo proyecto"})
