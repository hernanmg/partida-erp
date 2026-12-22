from datetime import datetime,timezone as tz,timedelta
from pathlib import Path
from unittest.mock import patch
import tempfile,threading,io,json,uuid,importlib,os
from django.test import SimpleTestCase,TestCase,Client,override_settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.conf import settings
from django.urls import reverse
from administration.tests import Factory
from administration.models import Document,Operation,Movement,Settlement
from mobile.models import ReceiptEnvelope,SecurityEvent
from mobile.roles import configure_roles
from .config import parse_config,AccessConfig,ConfigurationError
from .gateway import PrivateGateway
from .runtime import Control

HOST='gestion-demo.tailqa.ts.net'
def configuration():
    now=datetime.now(tz.utc)
    return dict(approved=True,mode='private-tailscale-serve',host=HOST,bind='127.0.0.1:18019',database_port=55435,funnel=False,approved_at=(now-timedelta(minutes=1)).isoformat(),expires_at=(now+timedelta(days=1)).isoformat(),members=[{'email':'qa@empresa-ficticia.demo','username':'iphone_quality','role':'Recepción'}])

class GatewayPolicy(SimpleTestCase):
    def setUp(self):
        self.config=parse_config(configuration());self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.seen=[]
        def app(env,start):self.seen.append(dict(env));start('200 OK',[]);return [b'APP']
        self.gateway=PrivateGateway(app,self.config,self.temp.name)
    def request(self,**change):
        env=dict(REMOTE_ADDR='127.0.0.1',HTTP_HOST=HOST,HTTP_TAILSCALE_USER_LOGIN='qa@empresa-ficticia.demo',PATH_INFO='/inicio/',REQUEST_METHOD='GET',**{})
        env.update(change);statuses=[];body=b''.join(self.gateway(env,lambda status,headers,*args:statuses.append((status,headers))))
        return statuses[0][0],body
    def test_policy_targets_only_this_nodes_ipv4_ipv6_https(self):
        from .policy import render_policy
        policy=render_policy(self.config,{'BackendState':'Running','Self':{'DNSName':HOST+'.','TailscaleIPs':['100.64.0.12','fd7a:115c:a1e0::12'],'Tags':[]}})
        self.assertEqual(policy['grants'],[{'src':['group:erp-iphone'],'dst':['erp-demo-v4','erp-demo-v6'],'ip':['tcp:443']}])
        self.assertNotIn('tagOwners',policy);self.assertNotIn('nodeAttrs',policy)
        self.assertIn('erp-demo-v6:55435',policy['tests'][0]['deny']);self.assertEqual(policy['groups']['group:erp-iphone'],list(self.config.members))
    def test_tagged_or_unexpected_node_is_not_accepted_for_personal_sso(self):
        from .policy import render_policy
        for node in ({'DNSName':HOST,'Tags':['tag:server'],'TailscaleIPs':['100.64.0.12']},{'DNSName':'other.tailqa.ts.net','TailscaleIPs':['100.64.0.12']},{'DNSName':HOST,'TailscaleIPs':['203.0.113.1']}):
            with self.assertRaises(ConfigurationError):render_policy(self.config,{'BackendState':'Running','Self':node})
    def test_policy_generation_does_not_bind_or_lock_the_running_gateway(self):
        import importlib.util,sys
        from .config import ROOT
        if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
        spec=importlib.util.spec_from_file_location('iphone_gateway_policy_test',ROOT/'iphone_gateway.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        status={'BackendState':'Running','Self':{'DNSName':HOST+'.','TailscaleIPs':['100.64.0.12','fd7a:115c:a1e0::12'],'Tags':[]}}
        with patch.object(module,'load_config',return_value=self.config),patch.object(sys,'argv',['iphone_gateway.py','--policy']),patch('pathlib.Path.is_file',return_value=True),patch('subprocess.check_output',return_value=json.dumps(status).encode()),patch('supervisor.read_status',return_value={'status':'running'}),patch('supervisor.health',return_value=True),patch('process_owner.atomic_json') as write,patch('msvcrt.locking',side_effect=AssertionError('must not lock a serving process')),patch('process_owner.listener',side_effect=AssertionError('must not bind or inspect a serving port')):
            module.main();write.assert_called_once();self.assertEqual(write.call_args.args[0],ROOT/'.runtime/iphone-policy.json');self.assertEqual(write.call_args.args[1]['grants'][0]['ip'],['tcp:443'])
    def test_configuration_is_disabled_by_default_and_bound_to_own_database(self):
        data=configuration();data['approved']=False
        with self.assertRaises(ConfigurationError):parse_config(data)
        for key,value in [('bind','0.0.0.0:18019'),('database_port',5432),('funnel',True),('host','*.example.com')]:
            with self.subTest(key=key):
                data=configuration();data[key]=value
                with self.assertRaises(ConfigurationError):parse_config(data)
    def test_expired_or_unbounded_authorizations_are_rejected(self):
        for expiry in (datetime.now(tz.utc)-timedelta(days=1),datetime.now(tz.utc)+timedelta(days=8)):
            data=configuration();data['expires_at']=expiry.isoformat()
            with self.assertRaises(ConfigurationError):parse_config(data)
    def test_seven_day_single_identity_pilot(self):
        data=configuration()
        start=datetime.fromisoformat(data['approved_at'])
        data['expires_at']=(start+timedelta(days=7)).isoformat()
        self.assertEqual(parse_config(data).expires-start,timedelta(days=7))
        data['members'].append({'email':'second@empresa-ficticia.demo','username':'iphone_second','role':'Recepción'})
        with self.assertRaises(ConfigurationError):parse_config(data)

    def test_duplicate_or_local_demo_identities_are_rejected(self):
        data=configuration();data['members'][0]['username']='administracion_demo'
        with self.assertRaises(ConfigurationError):parse_config(data)
        data=configuration();data['members']*=2
        with self.assertRaises(ConfigurationError):parse_config(data)
    def test_only_loopback_known_identity_and_exact_host_are_accepted(self):
        for change in ({'REMOTE_ADDR':'192.168.0.50'},{'HTTP_TAILSCALE_USER_LOGIN':''},{'HTTP_TAILSCALE_USER_LOGIN':'other@empresa-ficticia.demo'},{'HTTP_HOST':'evil.example.org'}):
            status,_=self.request(**change);self.assertNotEqual(status,'200 OK')
        self.assertEqual(self.seen,[])
        self.assertEqual(self.request()[0],'200 OK');self.assertEqual(self.seen[-1]['iaerp.iphone.principal'],'iphone_quality')
    def test_client_forwarded_identity_and_scheme_cannot_change_principal(self):
        self.request(HTTP_HOST='127.0.0.1:18019',HTTP_REMOTE_USER='administracion_demo',HTTP_X_FORWARDED_PROTO='http',HTTP_X_FORWARDED_HOST='evil.example.org',HTTP_AUTHORIZATION='Bearer made-up')
        env=self.seen[-1];self.assertEqual(env['iaerp.iphone.principal'],'iphone_quality');self.assertEqual(env['wsgi.url_scheme'],'https');self.assertEqual(env['HTTP_HOST'],HOST)
        for key in ('HTTP_X_FORWARDED_HOST','HTTP_REMOTE_USER','HTTP_AUTHORIZATION'):self.assertNotIn(key,env)
    def test_control_login_and_media_paths_are_never_forwarded(self):
        for path in ('/acceso-local/','/estado-local/','/__runtime__/identity','/__gateway__/stop','/admin/','/media/receipt.pdf','/static/../media/receipt.pdf'):
            self.assertNotEqual(self.request(PATH_INFO=path)[0],'200 OK')
        self.assertEqual(self.seen,[])
    def test_static_serving_cannot_read_private_files(self):
        root=Path(self.temp.name);(root/'mobile.css').write_text('body{}');(root/'private.py').write_text('SECRET')
        self.assertEqual(self.request(PATH_INFO='/static/mobile.css'),('200 OK',b'body{}'))
        self.assertEqual(self.request(PATH_INFO='/static/private.py')[0],'404 Not Found')
        self.assertEqual(self.request(PATH_INFO='/static/no-file.css')[0],'404 Not Found')
    def test_expiry_blocks_requests_before_application_runs(self):
        config=AccessConfig(HOST,datetime.now(tz.utc)-timedelta(seconds=1),self.config.members,self.config.approved_at)
        self.gateway.config=config;self.assertEqual(self.request()[0],'403 Forbidden');self.assertEqual(self.seen,[])
    def test_shutdown_requires_secret_and_exact_local_peer(self):
        event=threading.Event();app=Control(lambda env,start:[], 'test-only-secret',event)
        for addr,secret in [('127.0.0.1','wrong'),('192.168.1.3','test-only-secret')]:
            statuses=[];app({'PATH_INFO':'/__gateway__/stop','REQUEST_METHOD':'POST','REMOTE_ADDR':addr,'HTTP_X_IAERP_GATEWAY':secret},lambda status,headers:statuses.append(status));self.assertEqual(statuses,['403 Forbidden']);self.assertFalse(event.is_set())
        statuses=[];app({'PATH_INFO':'/__gateway__/stop','REQUEST_METHOD':'POST','REMOTE_ADDR':'127.0.0.1','HTTP_X_IAERP_GATEWAY':'test-only-secret'},lambda status,headers:statuses.append(status));self.assertEqual(statuses,['202 Accepted']);self.assertTrue(event.is_set())
    def test_supervisor_never_starts_gateway_without_approval(self):
        import sys
        from .config import ROOT
        if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
        from . import runtime
        root=Path(self.temp.name)
        with patch.multiple(runtime,CONFIG=root/'missing.json',STATE=root/'missing-state.json'),patch('subprocess.Popen') as spawn:
            self.assertEqual(runtime.maintain_gateway(),('disabled',''));spawn.assert_not_called()
    def test_failed_recovery_stays_halted_until_explicit_intervention(self):
        import sys,time
        from .config import ROOT
        if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
        from . import runtime
        root=Path(self.temp.name);consent=root/'fixture-consent.json';consent.write_text('{}');recovery=root/'recovery.json';now=time.time()
        recovery.write_text(json.dumps({'authorization':self.config.approved_at.isoformat(),'attempts':[now-80,now-50,now-22]}))
        with patch.multiple(runtime,CONFIG=consent,STATE=root/'no-state.json',RECOVERY=recovery),patch.object(runtime,'load_config',return_value=self.config),patch('process_owner.listener',return_value=None),patch('subprocess.Popen') as spawn:
            self.assertEqual(runtime.maintain_gateway()[0],'error');self.assertTrue(json.loads(recovery.read_text())['halted'])
            with patch.object(runtime.time,'time',return_value=now+600):self.assertEqual(runtime.maintain_gateway()[0],'error')
            spawn.assert_not_called()

class IphoneWorkflow(Factory,TestCase):
    def setUp(self):
        self.local_middleware=list(settings.MIDDLEWARE);self.local_root=settings.ROOT_URLCONF
        self.prepare();configure_roles()
        self.owner=get_user_model().objects.create_user('iphone_owner',email='owner@empresa-ficticia.demo');self.owner.set_unusable_password();self.owner.save();self.owner.groups.add(Group.objects.get(name='IA ERP 1.3 · Administración'))
        self.receiver=get_user_model().objects.create_user('iphone_receiver',email='receiver@empresa-ficticia.demo');self.receiver.set_unusable_password();self.receiver.save();self.receiver.groups.add(Group.objects.get(name='IA ERP 1.3 · Recepción'))
        middleware=list(settings.MIDDLEWARE);middleware.insert(middleware.index('django.contrib.auth.middleware.AuthenticationMiddleware')+1,'iphone_access.auth.IdentitySessionMiddleware')
        self.override=override_settings(ROOT_URLCONF='iphone_access.urls',ALLOWED_HOSTS=[HOST],CSRF_TRUSTED_ORIGINS=['https://'+HOST],MIDDLEWARE=middleware,AUTHENTICATION_BACKENDS=['iphone_access.auth.ApprovedIdentityBackend'],SESSION_COOKIE_NAME='__Host-iaerp_iphone_session',CSRF_COOKIE_NAME='__Host-iaerp_iphone_csrf',SESSION_COOKIE_SECURE=True,CSRF_COOKIE_SECURE=True)
        self.override.enable();self.addCleanup(self.override.disable)
        self.client=Client(enforce_csrf_checks=True,HTTP_HOST=HOST);self.client.defaults['iaerp.iphone.principal']=self.owner.username
        self.client.defaults['HTTP_USER_AGENT']='Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1'
        self.client.defaults['HTTP_ORIGIN']='https://'+HOST
    def post(self,url,data=None):
        self.client.get(url,secure=True)
        token=self.client.cookies['__Host-iaerp_iphone_csrf'].value
        return self.client.post(url,{'csrfmiddlewaretoken':token,**(data or {})},secure=True)
    def sign_in(self):return self.post('/accounts/login/')
    def counts(self):return tuple(model.objects.count() for model in (Document,Operation,Movement,Settlement))
    def qr(self):return json.dumps(dict(ver=1,fecha=str(self.today),cuit=self.supplier.cuit,tipoCmp=1,ptoVta=3,nroCmp=90000002,importe=121,moneda='PES',ctz=1,tipoDocRec=80,nroDocRec=self.company.cuit))
    def data(self):return dict(key=str(uuid.uuid4()),date=str(self.today),unit=self.unit.pk,center=self.center.pk,flow='purchase',document_type='invoice',letter='A',supplier=self.supplier.pk,point_of_sale=3,number=90000002,due_date=str(self.today),currency='ARS',exchange_rate='1',net='100',discount='0',vat='21',taxes='0',total='121',issuer_cuit=self.supplier.cuit,receiver_cuit=self.company.cuit,reviewed='on')
    def receive(self):
        response=self.post('/recepcion/nueva/',{'receipt_key':str(uuid.uuid4()),'origin':'mobile','qr':self.qr()});self.assertEqual(response.status_code,302);return response.url
    def test_sign_in_needs_csrf_and_internal_identity_and_uses_secure_cookies(self):
        page=self.client.get('/accounts/login/',secure=True);self.assertContains(page,'Entrar a IA ERP')
        self.assertEqual(self.client.post('/accounts/login/',{},secure=True).status_code,403)
        self.assertEqual(self.sign_in().status_code,302)
        for cookie in ('__Host-iaerp_iphone_session','__Host-iaerp_iphone_csrf'):
            self.assertTrue(self.client.cookies[cookie]['secure']);self.assertTrue(self.client.cookies[cookie]['httponly']);self.assertEqual(self.client.cookies[cookie]['samesite'],'Lax')
        self.assertTrue(SecurityEvent.objects.filter(actor=self.owner,action='iphone_login').exists())
        from .config import provision_members
        self.owner.refresh_from_db();original_password=self.owner.password
        config=AccessConfig(HOST,datetime.now(tz.utc)+timedelta(days=1),{self.owner.email:{'username':self.owner.username,'role':'Administración'}},datetime.now(tz.utc))
        provision_members(config);provision_members(config);self.owner.refresh_from_db();self.assertEqual(self.owner.password,original_password);self.assertEqual(self.client.get('/',secure=True).status_code,200)
        other=Client(HTTP_HOST=HOST);self.assertEqual(other.get('/accounts/login/',secure=True).status_code,403)
    def test_safari_navigation_and_camera_template_use_complete_existing_modules(self):
        self.sign_in()
        for path in ('/','/documentos/','/proveedores/','/clientes/','/tesoreria/','/pagos-cobranzas/','/diario/','/mayor/','/plan-cuentas/','/operaciones/','/revision/','/recepcion/nueva/'):
            self.assertEqual(self.client.get(path,secure=True).status_code,200,path)
        page=self.client.get('/recepcion/nueva/',secure=True);self.assertContains(page,'playsinline');self.assertContains(page,'capture="environment"');self.assertContains(page,'HEIC')
    def test_receiver_cannot_post_even_by_forging_approval_or_url(self):
        self.client.defaults['iaerp.iphone.principal']=self.receiver.username;self.sign_in();before=self.counts();url=self.receive()
        self.assertEqual(self.post(url,self.data()).status_code,403);self.assertEqual(self.post('/documentos/nuevo/',self.data()).status_code,403);self.assertEqual(self.client.get('/diario/',secure=True).status_code,403);self.assertEqual(self.counts(),before)
    def test_receipt_requires_human_approval_then_laptop_sees_same_document(self):
        self.sign_in();before=self.counts();url=self.receive();self.assertEqual(self.counts(),before)
        missing=self.data();missing.pop('reviewed');self.assertEqual(self.post(url,missing).status_code,200);self.assertEqual(self.counts(),before)
        self.assertEqual(self.post(url,self.data()).status_code,302);doc=Document.objects.get(number=90000002);self.assertEqual(doc.operation.created_by,self.owner);self.consistent()
        self.assertEqual(self.post(url,self.data()).status_code,302);self.assertEqual(Document.objects.filter(number=90000002).count(),1)
        with override_settings(ROOT_URLCONF=self.local_root,MIDDLEWARE=self.local_middleware,AUTHENTICATION_BACKENDS=['django.contrib.auth.backends.ModelBackend'],ALLOWED_HOSTS=['testserver']):
            laptop=Client();laptop.force_login(get_user_model().objects.get(username='administracion_demo'));self.assertContains(laptop.get('/documentos/'+str(doc.pk)+'/'),'90000002')
    def test_another_identity_cannot_reuse_a_session_or_an_inactive_user(self):
        self.sign_in();self.client.defaults['iaerp.iphone.principal']=self.receiver.username
        self.assertEqual(self.client.get('/',secure=True).status_code,403)
        self.receiver.is_active=False;self.receiver.save();self.assertEqual(self.sign_in().status_code,403)
    def test_logout_is_post_csrf_and_requires_a_new_explicit_sign_in(self):
        self.sign_in();self.assertEqual(self.client.get('/accounts/logout/',secure=True).status_code,405)
        self.assertEqual(self.post('/accounts/logout/').status_code,302)
        self.assertEqual(self.client.get('/',secure=True).status_code,302)
        self.assertContains(self.client.get('/accounts/login/',secure=True),'Entrar a IA ERP')
    def test_iphone_https_profile_keeps_same_isolated_database_and_strict_tls(self):
        from ia_erp import settings as baseline
        baseline_middleware=list(baseline.MIDDLEWARE)
        with patch.dict(os.environ,{'ERP_IPHONE_HOST':HOST}):profile=importlib.import_module('ia_erp.settings_iphone')
        self.assertEqual(baseline.MIDDLEWARE,baseline_middleware)
        self.assertEqual(profile.DATABASES['default']['PORT'],'55435');self.assertEqual(profile.DATABASES['default']['NAME'],'test_ia_erp_administrativo_demo_v13')
        self.assertEqual(profile.ALLOWED_HOSTS,[HOST]);self.assertTrue(profile.SESSION_COOKIE_SECURE and profile.CSRF_COOKIE_SECURE and profile.SECURE_SSL_REDIRECT);self.assertFalse(profile.DEBUG);self.assertIsNone(profile.SECURE_PROXY_SSL_HEADER)
