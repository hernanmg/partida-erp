from django.http import JsonResponse,HttpResponse
from django.shortcuts import render
from pathlib import Path

def manifest(request):
    response=JsonResponse({'id':'/','name':'IA ERP Administrativo 1.3 · Myanmar SAS','short_name':'IA ERP','lang':'es-AR','start_url':'/inicio/','scope':'/','display':'standalone','background_color':'#f3f7fa','theme_color':'#287b78',
        'icons':[{'src':'/static/pwa/icon-192.png','sizes':'192x192','type':'image/png','purpose':'any'},{'src':'/static/pwa/icon-512.png','sizes':'512x512','type':'image/png','purpose':'any maskable'}],
        'shortcuts':[{'name':'Recibir factura','url':'/recepcion/nueva/'},{'name':'Bandeja de comprobantes','url':'/revision/'}],
        'share_target':{'action':'/mobile/compartir/','method':'POST','enctype':'multipart/form-data','params':{'files':[{'name':'files','accept':['application/pdf','image/*']}]}}},content_type='application/manifest+json')
    response['Cache-Control']='no-cache';return response

def worker(request):
    response=HttpResponse((Path(__file__).resolve().parents[1]/'static/pwa/sw.js').read_text(encoding='utf-8'),content_type='application/javascript')
    response['Service-Worker-Allowed']='/';response['Cache-Control']='no-cache';return response

def offline(request):return render(request,'mobile/offline.html')
def install(request):return render(request,'mobile/install.html',{'title':'IA ERP en tu celular'})
