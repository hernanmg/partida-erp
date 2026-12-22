"""Web Share Target: volatile staging followed by authenticated CSRF confirmation."""
import secrets,time,uuid,threading
from django.core.cache.backends.locmem import LocMemCache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required
from django.shortcuts import render,redirect
from django.http import HttpResponseBadRequest,HttpResponseForbidden
from django.core.exceptions import ValidationError
from .forms import file_type
from .ingress import ingest
from .permissions import require,audit

store=LocMemCache('iaerp-v13-share-volatile',{'TIMEOUT':300,'OPTIONS':{'MAX_ENTRIES':8,'CULL_FREQUENCY':2}})
timers={};lock=threading.RLock()
def discard(token):
    store.delete(token)
    with lock:
        timer=timers.pop(token,None)
        if timer:timer.cancel()

@csrf_exempt
@require_POST
def target(request):
    origin=request.headers.get('Origin');expected=request.build_absolute_uri('/').rstrip('/')
    if origin and origin!=expected:return HttpResponseForbidden('El origen de esta solicitud de compartir no está autorizado.')
    if request.headers.get('Sec-Fetch-Site') not in (None,'none','same-origin'):return HttpResponseForbidden('Compartí el archivo desde el sistema o usá Cargar factura.')
    files=request.FILES.getlist('files')
    if not files or len(files)>3 or sum(f.size for f in files)>20*1024*1024:return HttpResponseBadRequest('Compartí hasta tres PDF o fotos, con un máximo total de 20 MB.')
    entries=[]
    try:
        for file in files:
            if file.size>10*1024*1024:raise ValidationError('Cada archivo debe pesar hasta 10 MB.')
            data=file.read();file_type(data[:48]);entries.append(dict(name=file.name[:160],data=data,key=uuid.uuid4()))
    except ValidationError as exc:return HttpResponseBadRequest('; '.join(exc.messages))
    marker=request.session.get('share_owner') or secrets.token_urlsafe(32);request.session['share_owner']=marker
    token=secrets.token_urlsafe(24);store.set(token,dict(marker=marker,files=entries),timeout=300)
    with lock:
        while len(timers)>=8:discard(next(iter(timers)))
        timer=threading.Timer(300,discard,args=(token,));timer.daemon=True;timers[token]=timer;timer.start()
    return redirect('share_confirm',token=token)

@require('mobile.receive_receipt')
def confirm(request,token):
    pending=store.get(token)
    if not pending or not secrets.compare_digest(pending['marker'],request.session.get('share_owner','')):
        return render(request,'mobile/share_expired.html',{'title':'Volver a compartir el comprobante'},status=410)
    if request.method=='POST':
        if request.POST.get('confirm')!='yes':discard(token);return redirect('receive_v13')
        try:
            for entry in pending['files']:ingest(request.user,data=entry['data'],filename=entry['name'],origin='share',request_key=entry['key'])
            discard(token);audit(request,'shared_receipts_confirmed');return redirect('inbox_list_v1')
        except ValidationError as exc:return render(request,'mobile/share_confirm.html',{'title':'Confirmar archivos compartidos','files':pending['files'],'error':'; '.join(exc.messages)},status=400)
    return render(request,'mobile/share_confirm.html',{'title':'Confirmar archivos compartidos','files':pending['files']})
