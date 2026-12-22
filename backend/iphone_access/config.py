from dataclasses import dataclass
from datetime import datetime,timezone,timedelta
from pathlib import Path
import json,re

ROOT=Path(__file__).resolve().parents[2]
CONFIG=ROOT/'.runtime/iphone-approved.json'
ROLES=('Administración','Recepción','Revisión','Tesorería','Consulta gerencial')
class ConfigurationError(ValueError):pass

def host_name(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}\.[a-z0-9][a-z0-9-]{0,62}\.ts\.net',value):
        raise ConfigurationError('Falta el nombre HTTPS privado exacto de la prueba.')
    return value

@dataclass(frozen=True)
class AccessConfig:
    host:str
    expires:datetime
    members:dict
    approved_at:datetime

def parse_config(data,now=None):
    now=now or datetime.now(timezone.utc)
    if data.get('approved') is not True or data.get('mode')!='private-tailscale-serve':
        raise ConfigurationError('El acceso iPhone está pendiente de autorización expresa. No se inició ningún servicio.')
    host=host_name(data.get('host'))
    if 'ejemplo' in host or 'example' in host:raise ConfigurationError('El nombre HTTPS sigue siendo un ejemplo.')
    try:
        approved=datetime.fromisoformat(data['approved_at']);expires=datetime.fromisoformat(data['expires_at'])
        if approved.tzinfo is None or expires.tzinfo is None:raise ValueError()
    except (KeyError,ValueError,TypeError) as exc:raise ConfigurationError('La prueba debe tener inicio y vencimiento con zona horaria.') from exc
    if approved>now+timedelta(minutes=5) or not approved<expires or expires-approved>timedelta(days=7) or expires<=now:
        raise ConfigurationError('La autorización está vencida o supera los siete días de prueba.')
    members={};usernames=set()
    if not isinstance(data.get('members'),list) or len(data['members'])!=1:raise ConfigurationError('Este piloto inicial requiere exactamente una identidad autorizada.')
    for row in data['members']:
        email=row.get('email','').strip().lower();username=row.get('username','');role=row.get('role')
        if not re.fullmatch(r'[^\s,@]+@[^\s,@]+\.[a-z]{2,}',email) or email.endswith(('.invalid','.example','.test')):
            raise ConfigurationError('Hay un participante sin una identidad real autorizada.')
        if not re.fullmatch(r'iphone_[a-z0-9_]{3,50}',username) or role not in ROLES or email in members or username in usernames:
            raise ConfigurationError('La lista de participantes contiene un usuario, rol o duplicado incompatible.')
        members[email]={'username':username,'role':role};usernames.add(username)
    if data.get('bind')!='127.0.0.1:18019' or data.get('database_port')!=55435 or data.get('funnel') is not False:
        raise ConfigurationError('La configuración intenta salir del entorno privado de 1.2.')
    return AccessConfig(host,expires,members,approved)

def load_config(path=CONFIG):
    try:data=json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError as exc:raise ConfigurationError('La preparación está lista, pero falta la autorización del acceso iPhone. No se abrió ningún puerto.') from exc
    return parse_config(data)

def provision_members(config):
    """Run only by the future authorized activation, never on an HTTP request."""
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group
    from django.db import transaction
    from mobile.models import SecurityEvent
    with transaction.atomic():
        for email,row in config.members.items():
            user,created=get_user_model().objects.get_or_create(username=row['username'],defaults={'email':email,'is_active':True})
            if not created and (user.email.lower()!=email or user.is_superuser or user.is_staff):raise ConfigurationError('Un usuario existente no coincide con el participante autorizado.')
            user.is_active=True
            if created or user.has_usable_password():user.set_unusable_password()
            user.save()
            group=Group.objects.get(name='IA ERP 1.3 · '+row['role']);user.groups.set([group]);user.user_permissions.clear()
            SecurityEvent.objects.create(actor=user,action='iphone_access_configured',route='private_activation',detail=row['role'])
