import base64
import hashlib
import hmac
import json
import re
import time

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from launcher_validation import activate
from remote_validation import APPROVAL, config
from validation_env import PRIVATE, atomic_private, crypt

FACTOR = PRIVATE / 'remote-contadora-totp.dpapi'
SESSION_FACTOR = 'myanmar_remote_factor'


def totp(secret, step):
    mac = hmac.digest(secret, step.to_bytes(8, 'big'), 'sha1')
    offset = mac[-1] & 15
    return f'{(int.from_bytes(mac[offset:offset+4], "big") & 0x7fffffff) % 1000000:06d}'


def matching_step(secret, submitted, last=-1):
    if not re.fullmatch(r'[0-9]{6}', submitted):
        return None
    now = int(time.time()) // 30
    return next((step for step in (now, now - 1, now + 1)
                 if step > last and hmac.compare_digest(totp(secret, step), submitted)), None)


def factor_state():
    try:
        return json.loads(crypt(FACTOR.read_bytes(), decrypt=True))
    except FileNotFoundError:
        return None


def save_factor(secret, step):
    atomic_private(FACTOR, crypt(json.dumps({'secret': secret.hex(), 'last': step}).encode()))


def verified_session(request):
    state = factor_state()
    return bool(state and request.session.get(SESSION_FACTOR) ==
                hashlib.sha256(bytes.fromhex(state['secret'])).hexdigest())


def limited(request, purpose):
    key = 'myanmar-remote:' + purpose
    count = cache.get(key, 0)
    if count >= 8:
        return True
    cache.set(key, count + 1, 900)
    return False


class CodeForm(forms.Form):
    token = forms.RegexField(r'^[0-9]{6}$', label='Código de seis dígitos del autenticador')


class SetupForm(CodeForm):
    password = forms.CharField(label='Contraseña personal del ERP', widget=forms.PasswordInput, max_length=256, strip=False)
    confirmation = forms.CharField(label='Repetí la contraseña', widget=forms.PasswordInput, max_length=256, strip=False)

    def clean(self):
        values = super().clean()
        if 'password' in values and 'confirmation' in values and values['password'] != values['confirmation']:
            self.add_error('confirmation', 'Las contraseñas deben coincidir.')
        return values


class InvitationForm(forms.Form):
    code = forms.CharField(label='Código de activación', widget=forms.PasswordInput, max_length=128)


class RemoteAccountMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def process_view(self, request, view, args, kwargs):
        name = request.resolver_match.url_name
        if request.user.is_authenticated and request.user.get_username() != 'contadora':
            return HttpResponseForbidden()
        # The activation/login screens also need the read-only connection probe.
        # The outer gateway still requires the approved Tailscale identity.
        if name == 'online_v13' and request.method == 'GET':
            return None
        if name == 'login' and request.method == 'POST' and request.POST.get('username', '').strip() != 'contadora':
            from django.contrib.auth.forms import AuthenticationForm
            return render(request, 'administration/login.html', {
                'form': AuthenticationForm(request),
                'account_notice': 'Tu usuario es contadora. El código del autenticador se ingresa después de la contraseña, en la pantalla siguiente.',
            }, status=403)
        if name in {'login', 'logout', 'remote_enroll', 'remote_verify', 'remote_entry', 'remote_shortcut', 'remote_guide'}:
            return None
        if not request.user.is_authenticated:
            return redirect('login')
        if not verified_session(request):
            return redirect('remote_verify' if factor_state() else 'remote_enroll')

    def __call__(self, request):
        return self.get_response(request)


@sensitive_post_parameters()
@require_http_methods(['GET', 'POST'])
def enroll(request):
    config()
    if factor_state():
        return redirect('remote_verify' if request.user.is_authenticated else 'login')
    digest = json.loads(APPROVAL.read_text(encoding='utf-8')).get('enrollment_sha256', '')
    if not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest):
        return HttpResponseForbidden()
    pending = request.session.get('myanmar_enrollment') == digest
    if request.method == 'POST' and limited(request, 'enrollment'):
        return HttpResponse('Esperá 15 minutos antes de reintentar la activación.', status=429)
    form = (SetupForm if pending else InvitationForm)(request.POST if request.method == 'POST' else None)
    generation = json.loads(APPROVAL.read_text(encoding='utf-8')).get('totp_generation', '')
    material = 'contadora-totp:' + digest + (':' + generation if generation else '')
    secret = hmac.digest(settings.SECRET_KEY.encode(), material.encode(), 'sha256')[:20]
    if form.is_valid():
        if not pending:
            candidate = hashlib.sha256(form.cleaned_data['code'].encode()).hexdigest()
            if hmac.compare_digest(candidate, digest):
                request.session.cycle_key()
                request.session['myanmar_enrollment'] = digest
                return redirect('remote_enroll')
            form.add_error('code', 'El código de activación es incorrecto.')
        else:
            step = matching_step(secret, form.cleaned_data['token'])
            if step is None:
                form.add_error('token', 'Revisá el código de tu autenticador.')
            else:
                owner = get_user_model().objects.get(username='contadora')
                password = form.cleaned_data['password']
                try:
                    if not owner.is_active:
                        activate('contadora', password)
                    elif not owner.check_password(password):
                        raise ValidationError('Ingresá la contraseña actual de contadora.')
                except ValidationError as exc:
                    form.add_error('password', exc)
                else:
                    save_factor(secret, step)
                    request.session.pop('myanmar_enrollment', None)
                    cache.delete('myanmar-remote:enrollment')
                    return redirect('login')
    return render(request, 'administration/remote_activation.html', {
        'title': 'Activar cuenta de contadora', 'form': form,
        'authenticator_qr': setup_qr(secret) if pending else '',
    })


@sensitive_post_parameters()
@require_http_methods(['GET', 'POST'])
def verify(request):
    if not request.user.is_authenticated:
        return redirect('login')
    if verified_session(request):
        return redirect('home_v13')
    state = factor_state()
    if not state:
        return redirect('remote_enroll')
    form = CodeForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and limited(request, 'factor'):
        return HttpResponse('Esperá 15 minutos antes de reintentar.', status=429)
    if form.is_valid():
        secret = bytes.fromhex(state['secret'])
        step = matching_step(secret, form.cleaned_data['token'], state['last'])
        if step is not None:
            save_factor(secret, step)
            request.session.cycle_key()
            request.session[SESSION_FACTOR] = hashlib.sha256(secret).hexdigest()
            cache.delete('myanmar-remote:factor')
            return redirect('home_v13')
        form.add_error('token', 'Código incorrecto o ya utilizado. Si acabás de usarlo, esperá el siguiente.')
    return render(request, 'administration/remote_activation.html', {
        'title': 'Confirmar segundo factor', 'form': form, 'verifying': True,
    })


def setup_qr(secret):
    # Generated entirely on this computer. Never sent to a QR service or logged.
    import sys
    from io import BytesIO
    from urllib.parse import urlencode
    from validation_env import ROOT
    runtime = str(ROOT / 'security_runtime')
    if runtime not in sys.path:
        sys.path.insert(0, runtime)
    import qrcode
    from qrcode.image.svg import SvgPathImage
    query = urlencode({'secret': base64.b32encode(secret).decode(), 'issuer': 'IA ERP Myanmar',
                       'algorithm': 'SHA1', 'digits': '6', 'period': '30'})
    image = qrcode.make('otpauth://totp/IA%20ERP%20Myanmar%3Acontadora?' + query,
                        image_factory=SvgPathImage, border=4)
    output = BytesIO()
    image.save(output)
    return output.getvalue().decode('utf-8')


@require_http_methods(['GET'])
def entry(request):
    config()
    if not factor_state():
        return redirect('remote_enroll')
    if request.user.is_authenticated and verified_session(request):
        return redirect('home_v13')
    return redirect('login')


@require_http_methods(['GET'])
def shortcut(request):
    from urllib.parse import quote
    host, _, _ = config()
    response = HttpResponse('[InternetShortcut]\r\nURL=https://' + host + '/entrar/\r\n',
                            content_type='application/octet-stream')
    response['Content-Disposition'] = ('attachment; filename="IA ERP - Myanmar SAS.url"; '
        "filename*=UTF-8''" + quote('IA ERP — Myanmar SAS.url'))
    response['Cache-Control'] = 'no-store'
    return response


@require_http_methods(['GET'])
def guide(request):
    return render(request, 'administration/remote_guide.html')
