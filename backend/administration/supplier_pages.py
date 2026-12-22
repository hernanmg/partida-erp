from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.db.models import Q, Value
from django.db.models.functions import Replace
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from suppliers.models import Supplier, SupplierChange
from .forms import SupplierForm


FIELDS = ('cuit', 'business_name', 'trade_name', 'tax_condition', 'address', 'phone',
          'email', 'notes', 'active')


def can_manage(user, action):
    return user.has_perm('mobile.manage_contacts') and user.has_perm(f'suppliers.{action}_supplier')


def values(supplier):
    return {key: getattr(supplier, key) for key in FIELDS}


@transaction.atomic
def save_supplier(form, user, *, channel='directory'):
    current = Supplier.objects.select_for_update().get(pk=form.instance.pk) if form.instance.pk else None
    before = values(current) if current else {}
    supplier = form.save(commit=False)
    if channel == 'invoice':
        supplier.active = True
    supplier.save()
    after = values(supplier)
    if before != after:
        SupplierChange.objects.create(supplier=supplier, actor=user, before=before, after=after, channel=channel)
    return supplier


@require_http_methods(['GET', 'HEAD', 'POST'])
def directory(request, pk=None):
    if not request.user.has_perm('suppliers.view_supplier'):
        return HttpResponseForbidden('Tu perfil no puede consultar proveedores.')
    route = request.resolver_match.url_name
    instance = get_object_or_404(Supplier, pk=pk) if pk is not None else None
    if route == 'supplier_detail_v1':
        if request.method == 'POST':
            return HttpResponseForbidden('Los cambios se guardan desde el formulario de edición.')
        return render(request, 'administration/supplier_detail.html', {
            'title': instance.business_name, 'supplier': instance,
            'history': instance.changes.select_related('actor'),
            'can_edit': can_manage(request.user, 'change'),
        })
    if route in ('supplier_create_v1', 'supplier_edit_v1'):
        if not can_manage(request.user, 'change' if instance else 'add'):
            return HttpResponseForbidden('Tu perfil no puede modificar proveedores.')
        form = SupplierForm(request.POST if request.method == 'POST' else None, instance=instance)
        if request.method == 'POST' and form.is_valid():
            try:
                supplier = save_supplier(form, request.user)
                messages.success(request, 'Proveedor guardado.')
                return redirect('supplier_detail_v1', pk=supplier.pk)
            except (ValidationError, DatabaseError) as exc:
                from .views import error
                error(form, exc)
        duplicate = None
        if request.method == 'POST':
            from .receipt_workflow import supplier_by_cuit
            duplicate = supplier_by_cuit(request.POST.get('cuit'))
            if duplicate and duplicate.pk == pk:
                duplicate = None
        return render(request, 'administration/form.html', {
            'title': 'Editar proveedor' if instance else 'Nuevo proveedor', 'form': form,
            'existing_supplier_url': reverse('supplier_detail_v1', args=[duplicate.pk]) if duplicate else None,
        })
    if request.method == 'POST':
        return HttpResponseForbidden('Usá la acción Nuevo proveedor o Editar.')
    query = request.GET.get('q', '').strip()
    suppliers = Supplier.objects.all()
    if query:
        search = Q(business_name__icontains=query) | Q(trade_name__icontains=query)
        digits = ''.join(char for char in query if char.isascii() and char.isdigit())
        if digits and all(char in '0123456789 -' for char in query):
            suppliers = suppliers.annotate(
                normalized_cuit=Replace(Replace('cuit', Value('-'), Value('')), Value(' '), Value('')),
            )
            search |= Q(normalized_cuit__icontains=digits)
        suppliers = suppliers.filter(search)
    return render(request, 'administration/supplier_directory.html', {
        'title': 'Proveedores', 'suppliers': suppliers,
        'can_create': can_manage(request.user, 'add'), 'can_edit': can_manage(request.user, 'change'),
    })
