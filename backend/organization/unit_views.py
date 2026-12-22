import json
import re
from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST
from mobile.models import SecurityEvent
from mobile.permissions import require
from .models import BusinessUnit, Company, CostCenter


def company():
    return get_object_or_404(Company, cuit='30718772563', active=True)


class UnitForm(forms.ModelForm):
    initial_center = forms.CharField(label='Centro de costos inicial', max_length=140,
        initial='Administración', help_text='Se creará junto con la unidad. Los centros existentes no se modifican.')
    class Meta:
        model = BusinessUnit
        fields = ['code', 'name', 'description']
    def __init__(self, *args, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        self.instance.company = company
        if self.instance.pk:
            self.fields.pop('initial_center')
    def clean_code(self):
        value = self.cleaned_data['code'].strip().upper()
        if not re.fullmatch(r'[A-Z0-9][A-Z0-9_-]{0,19}', value):
            raise forms.ValidationError('Usá hasta 20 letras sin acentos, números, guion o guion bajo.')
        if BusinessUnit.objects.filter(code__iexact=value).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya existe una unidad con este código. Buscala en el listado.')
        if not self.instance.pk and CostCenter.objects.filter(code__iexact=value + '-ADM').exists():
            raise forms.ValidationError('El código del centro inicial ya está utilizado. Elegí otro código para la unidad.')
        return value
    def clean_name(self):
        value = ' '.join(self.cleaned_data['name'].split())
        if BusinessUnit.objects.filter(company=self.company, name__iexact=value).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya existe una unidad con este nombre, incluso si está inactiva.')
        return value


def snapshot(unit):
    return {field: getattr(unit, field) for field in ('code', 'name', 'description', 'active')}


def audit_unit(request, unit, action, before, after):
    events = []
    for field in sorted(before.keys() | after.keys()):
        if before.get(field) == after.get(field):
            continue
        for phase, values in [('anterior', before), ('actual', after)]:
            if field not in values:
                continue
            value = str(values[field])
            for index in range(max(1, (len(value) + 47) // 48)):
                detail = json.dumps({'unit': unit.pk, 'field': field, 'phase': phase,
                    'part': index + 1, 'value': value[index*48:(index+1)*48]}, ensure_ascii=False)
                assert len(detail) <= 240
                events.append(SecurityEvent(actor=request.user, action=action,
                    route=request.resolver_match.url_name, detail=detail))
    SecurityEvent.objects.bulk_create(events)


@require('organization.view_businessunit')
@require_http_methods(['GET'])
def units(request):
    owner = company()
    query = BusinessUnit.objects.filter(company=owner).prefetch_related('cost_centers')
    search = request.GET.get('q', '').strip()
    if search:
        query = query.filter(Q(name__icontains=search) | Q(code__icontains=search))
    state = request.GET.get('estado', '')
    if state in ('activa', 'inactiva'):
        query = query.filter(active=state == 'activa')
    events = list(SecurityEvent.objects.filter(action__in=['unit_created','unit_updated','unit_deactivated','unit_reactivated']).select_related('actor')[:40])
    labels = {'unit_created':'Alta','unit_updated':'Edición','unit_deactivated':'Desactivación','unit_reactivated':'Reactivación'}
    fields = {'code':'Código','name':'Nombre','description':'Descripción','active':'Activa','initial_center':'Centro inicial'}
    for event in events:
        data = json.loads(event.detail)
        event.ui_label = labels[event.action]
        event.ui_text = f"Unidad {data['unit']} · {fields.get(data['field'],data['field'])} ({data['phase']}): {data['value']}"
    return render(request, 'organization/units.html', {'title':'Unidades de negocio', 'company':owner,
        'units':query, 'q':search, 'state':state, 'events':events,
        'can_add':request.user.has_perm('organization.add_businessunit'),
        'can_edit':request.user.has_perm('organization.change_businessunit')})


@require_http_methods(['GET', 'POST'])
def edit(request, pk=None):
    permission = 'organization.change_businessunit' if pk else 'organization.add_businessunit'
    return require(permission)(_edit)(request, pk)


def _edit(request, pk):
    owner = company()
    unit = get_object_or_404(BusinessUnit, pk=pk, company=owner) if pk else None
    form = UnitForm(company=owner, instance=unit)
    if request.method == 'POST':
        try:
            with transaction.atomic():
                Company.objects.select_for_update().get(pk=owner.pk)
                current = get_object_or_404(BusinessUnit.objects.select_for_update(), pk=pk, company=owner) if pk else None
                before = snapshot(current) if current else {}
                form = UnitForm(request.POST, company=owner, instance=current)
                if form.is_valid():
                    saved = form.save(commit=False)
                    saved.company = owner
                    saved.save()
                    after = snapshot(saved)
                    if not pk:
                        CostCenter.objects.create(business_unit=saved, code=saved.code+'-ADM', name=form.cleaned_data['initial_center'])
                        after['initial_center'] = form.cleaned_data['initial_center']
                    audit_unit(request, saved, 'unit_updated' if pk else 'unit_created', before, after)
                    messages.success(request, 'Unidad actualizada.' if pk else 'Unidad y centro de costos inicial creados.')
                    return redirect('business_units')
        except IntegrityError:
            form.add_error(None, 'El código ya fue utilizado. Revisá el listado; no se guardaron cambios.')
    return render(request, 'organization/unit_form.html', {'title':'Editar unidad de negocio' if pk else 'Nueva unidad de negocio',
        'form':form, 'company':owner, 'unit':unit})


@require('organization.change_businessunit')
@require_POST
def status(request, pk):
    desired = request.POST.get('estado')
    if desired not in ('activa', 'inactiva'):
        from django.http import HttpResponseBadRequest
        return HttpResponseBadRequest('Seleccioná activar o desactivar la unidad.')
    with transaction.atomic():
        owner = company()
        Company.objects.select_for_update().get(pk=owner.pk)
        unit = get_object_or_404(BusinessUnit.objects.select_for_update(), pk=pk, company=owner)
        before = snapshot(unit)
        unit.active = desired == 'activa'
        if before['active'] != unit.active:
            unit.save(update_fields=['active'])
            audit_unit(request, unit, 'unit_reactivated' if unit.active else 'unit_deactivated', before, snapshot(unit))
        messages.success(request, 'Unidad reactivada para nuevas operaciones.' if unit.active else 'Unidad desactivada. Su historial y movimientos se conservan.')
    return redirect('business_units')
