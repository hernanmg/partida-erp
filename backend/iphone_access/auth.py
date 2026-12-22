from django.contrib.auth.backends import ModelBackend
from django.contrib.auth import get_user_model,login,logout
from django.shortcuts import render,redirect
from django.http import HttpResponseForbidden
from django.views.decorators.http import require_http_methods
from django.utils.http import url_has_allowed_host_and_scheme
from mobile.permissions import audit

class ApprovedIdentityBackend(ModelBackend):
    def authenticate(self,request,approved_user=None,**kwargs):
        if not request or not approved_user or request.META.get('iaerp.iphone.principal')!=approved_user:return None
        user=get_user_model().objects.filter(username=approved_user,is_active=True,is_staff=False,is_superuser=False).first()
        return user if user and user.username.startswith('iphone_') else None

class IdentitySessionMiddleware:
    def __init__(self,get_response):self.get_response=get_response
    def __call__(self,request):
        principal=request.META.get('iaerp.iphone.principal')
        if not principal:return HttpResponseForbidden('Este acceso requiere una conexión privada autenticada.')
        if request.user.is_authenticated and (request.user.username!=principal or request.user.is_staff or request.user.is_superuser):
            audit(request,'iphone_identity_mismatch');logout(request)
            return HttpResponseForbidden('La identidad de la sesión cambió. Volvé a ingresar desde tu acceso autorizado.')
        return self.get_response(request)

@require_http_methods(['GET','POST'])
def sign_in(request):
    principal=request.META.get('iaerp.iphone.principal')
    if not principal:return HttpResponseForbidden('No se pudo verificar tu identidad privada.')
    target=request.POST.get('next',request.GET.get('next','/inicio/'))
    if not url_has_allowed_host_and_scheme(target,allowed_hosts={request.get_host()},require_https=True):target='/inicio/'
    if request.method=='POST':
        from django.contrib.auth import authenticate
        user=authenticate(request,approved_user=principal)
        if user is None:return HttpResponseForbidden('Tu usuario está deshabilitado o todavía no tiene acceso autorizado.')
        login(request,user);audit(request,'iphone_login');return redirect(target)
    return render(request,'mobile/iphone_login.html',{'title':'Acceso privado a IA ERP','next':target})

@require_http_methods(['POST'])
def sign_out(request):
    if request.user.is_authenticated:audit(request,'iphone_logout')
    logout(request);return redirect('login')
