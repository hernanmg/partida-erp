/* UI state stays in memory. No passwords, documents, queues or finance data in browser storage. */
(() => {
 'use strict';
 let serverOnline=false,checking=false,deferredInstall=null,restoring=false;
 const status=document.getElementById('network-status');
 const authenticationPage=Boolean(document.querySelector('.auth-panel form[data-authentication-form]'));
 const sensitive=!authenticationPage&&document.body.dataset.authenticated==='true';
 const expectedUser=document.body.dataset.userId||'';
 const leavePrivatePage=target=>{const main=document.getElementById('main');if(main){main.style.visibility='hidden';main.inert=true;}location.replace(target);};
 const setNetwork=(online,label)=>{
   serverOnline=online;document.body.classList.toggle('server-offline',!online);
   if(status){status.textContent=label||(online?'Conectado':(authenticationPage?'Estado de acceso sin confirmar':'Sin conexión'));status.title=online?'Conexión confirmada con el servidor':'Sin conexión confirmada con el servidor';status.dataset.online=String(online);}
 };
 async function checkConnection(){
   if(checking)return;checking=true;const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),5000);
   try{const response=await fetch('/mobile/estado/?v=20261208&probe='+Date.now(),{credentials:'same-origin',cache:'no-store',redirect:'error',signal:abort.signal});
     if(response.status===401||response.status===403){setNetwork(false,'Acceso no autorizado');if(sensitive)leavePrivatePage('/accounts/login/');return;}
     if(response.redirected||!response.headers.get('Content-Type')?.includes('application/json'))throw Error('Connection response is not JSON');
     const data=await response.json();
     setNetwork(response.ok&&data.online===true);
     if(sensitive&&response.ok&&!data.authenticated){leavePrivatePage('/accounts/login/?next='+encodeURIComponent(location.pathname));return;}
     if(sensitive&&response.ok&&String(data.user_id)!==expectedUser){leavePrivatePage('/inicio/');return;}
     if(restoring){const main=document.getElementById('main');if(main){main.style.visibility='';main.inert=false;}restoring=false;}
   }catch(_){setNetwork(false);if(restoring)location.replace('/sin-conexion/');}finally{clearTimeout(timer);checking=false;}
 }
 checkConnection();setInterval(()=>{if(!document.hidden)checkConnection();},20000);
 addEventListener('online',checkConnection);addEventListener('offline',()=>setNetwork(false));
 document.addEventListener('visibilitychange',()=>{if(!document.hidden)checkConnection();});
 const busy=new WeakSet();
 document.addEventListener('submit',event=>{
   const form=event.target;if(form.method.toLowerCase()!=='post')return;
   const authenticationForm=authenticationPage&&form.hasAttribute('data-authentication-form');
   // Password/OTP POST is checked by the server; an auxiliary ping must not deadlock login.
   // Financial forms retain the original fail-closed connection guard.
   if(!serverOnline&&!authenticationForm){event.preventDefault();setNetwork(false,'Sin confirmación del servidor');const alert=document.getElementById('connection-warning');if(alert){alert.hidden=false;alert.scrollIntoView({block:'nearest'});}checkConnection();return;}
   if(busy.has(form)){event.preventDefault();return;}
   busy.add(form);form.setAttribute('aria-busy','true');
 },true);
 addEventListener('pageshow',event=>{document.querySelectorAll('form').forEach(form=>{busy.delete(form);form.removeAttribute('aria-busy');});if(event.persisted&&sensitive){restoring=true;const main=document.getElementById('main');if(main){main.style.visibility='hidden';main.inert=true;}}checkConnection();});
 // Keep every table column accessible on a small screen, as labelled rows.
 document.querySelectorAll('.table-wrap table').forEach(table=>{
   const headings=[...table.querySelectorAll('thead th')].map(th=>th.textContent.trim());
   table.querySelectorAll('tbody tr').forEach(row=>[...row.children].forEach((cell,index)=>{if(cell.colSpan===1)cell.dataset.label=headings[index]||'Acción';}));
   table.classList.add('mobile-ready');
 });
 document.querySelectorAll('input[type=number]').forEach(input=>{input.inputMode=(input.step&&input.step!=='1')?'decimal':'numeric';});
 document.querySelector('.mobile-more')?.addEventListener('click',()=>document.querySelector('.menu-toggle')?.click());
 const camera=document.getElementById('camera-file'),file=document.getElementById('id_file'),origin=document.getElementById('id_origin'),selection=document.getElementById('file-selection');
 camera?.addEventListener('change',()=>{if(camera.files.length){file.value='';if(origin)origin.value='camera';if(selection)selection.textContent='Fotografía seleccionada. Se enviará al servidor al confirmar.';}});
 file?.addEventListener('change',()=>{if(file.files.length){if(camera)camera.value='';if(origin)origin.value=matchMedia('(pointer: coarse)').matches||innerWidth<981?'mobile':'desktop';if(selection)selection.textContent=file.files[0].name;}});
 const blocked=document.getElementById('blocked-paths');
 if(blocked){const paths=JSON.parse(blocked.textContent);document.querySelectorAll('a.button,a.row-link').forEach(link=>{try{const path=new URL(link.href,location.origin).pathname;if(paths.includes(path))link.hidden=true;}catch(_){}});}
 async function registerPWA(){
   const label=document.getElementById('pwa-status');
   if(authenticationPage)return; // PWA installation starts only after authentication, never across its redirects.
   if(!isSecureContext||!('serviceWorker' in navigator)){if(label)label.textContent='La instalación requiere HTTPS y un navegador compatible. Podés usar todas tus funciones desde el navegador.';return;}
   try{const registration=await navigator.serviceWorker.register('/sw.js',{scope:'/'});
     const offer=()=>{if(registration.waiting&&navigator.serviceWorker.controller){const banner=document.getElementById('app-update');if(banner)banner.hidden=false;document.getElementById('activate-update')?.addEventListener('click',()=>{if(!document.querySelector('form[aria-busy=true]'))registration.waiting.postMessage('ACTIVATE_UPDATE');});}};
     offer();registration.addEventListener('updatefound',()=>{registration.installing?.addEventListener('statechange',offer);});
     navigator.serviceWorker.addEventListener('controllerchange',()=>{if(document.getElementById('app-update')&&!document.getElementById('app-update').hidden)location.reload();});
     await navigator.serviceWorker.ready;document.documentElement.dataset.swState='ready';if(label)label.textContent=matchMedia('(display-mode: standalone)').matches||navigator.standalone?'IA ERP está abierto como aplicación.':'IA ERP está preparado para acceso desde la pantalla de inicio. Seguí las indicaciones de tu navegador.';}
   catch(_){document.documentElement.dataset.swState='unavailable';if(label)label.textContent='La aplicación sigue disponible en el navegador. No se pudo preparar el acceso de inicio.';}
 }
 addEventListener('beforeinstallprompt',event=>{event.preventDefault();deferredInstall=event;const button=document.getElementById('install-pwa');if(button)button.hidden=false;});
 document.getElementById('install-pwa')?.addEventListener('click',async()=>{if(deferredInstall){await deferredInstall.prompt();await deferredInstall.userChoice;deferredInstall=null;document.getElementById('install-pwa').hidden=true;}});
 registerPWA();
})();
