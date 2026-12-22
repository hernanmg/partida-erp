/* Public assets only. No private pages, documents, API data or POST queues. */
const VERSION='iaerp-v12-public-connection-20261208';
const PUBLIC=['/static/pwa/offline-connection-20261208.html','/static/mobile.css','/static/mobile-connection-20261208.js','/static/administration.css','/static/administration.js','/static/pwa/icon-192.png','/static/pwa/icon-512.png'];
self.addEventListener('install',event=>{event.waitUntil(caches.open(VERSION).then(cache=>Promise.all(PUBLIC.map(path=>fetch(path,{credentials:'omit',cache:'reload'}).then(response=>{if(!response.ok)throw Error('public asset unavailable');return cache.put(path,response);})))));});
self.addEventListener('activate',event=>{event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(key=>key.startsWith('iaerp-v12-public-')&&key!==VERSION).map(key=>caches.delete(key)))).then(()=>self.clients.claim()));});
self.addEventListener('message',event=>{if(event.data==='ACTIVATE_UPDATE')self.skipWaiting();});
self.addEventListener('fetch',event=>{
 const url=new URL(event.request.url);
 if(url.origin!==self.location.origin)return;
 if(event.request.method!=='GET'){
   event.respondWith(fetch(event.request).catch(()=>new Response('No se pudo confirmar la operación en el servidor. No la consideres completada. Volvé a conectarte y verificá el estado.',{status:503,headers:{'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store'}})));return;
 }
 if(PUBLIC.includes(url.pathname)){
   event.respondWith(caches.open(VERSION).then(async cache=>(await cache.match(url.pathname))||fetch(event.request)));return;
 }
 event.respondWith(fetch(event.request,{cache:'no-store'}).catch(async()=>{
   if(event.request.mode==='navigate'){const response=await caches.match('/static/pwa/offline-connection-20261208.html');if(response)return new Response(await response.text(),{status:503,headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}});}
   return new Response('Sin conexión al servidor',{status:503,headers:{'Cache-Control':'no-store'}});
 }));
});
