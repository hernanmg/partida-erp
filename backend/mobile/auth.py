import hashlib
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from .models import SecurityEvent

class ProtectedLoginView(LoginView):
    template_name='administration/login.html'
    def form_valid(self,form):
        cache.delete(self.attempt_key());response=super().form_valid(form)
        SecurityEvent.objects.create(actor=self.request.user,action='login_success',route='login');return response
    def attempt_key(self):
        value=self.request.META.get('REMOTE_ADDR','')+'|'+self.request.POST.get('username','').casefold()
        return 'login-v13:'+hashlib.sha256(value.encode()).hexdigest()
    def form_invalid(self,form):
        key=self.attempt_key();count=cache.get(key,0)+1;cache.set(key,count,900)
        SecurityEvent.objects.create(action='login_failed',route='login')
        return super().form_invalid(form)
    def post(self,request,*args,**kwargs):
        if cache.get(self.attempt_key(),0)>=8:
            form=self.get_form();form.add_error(None,'Se alcanzó el límite de intentos. Esperá 15 minutos antes de volver a ingresar.')
            return self.render_to_response(self.get_context_data(form=form),status=429)
        return super().post(request,*args,**kwargs)
