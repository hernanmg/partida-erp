/* Local-only QR reader. Native detection is optional; jsQR is bundled locally. */
(function (root) {
  'use strict';
  const cameraErrors = {
    NotAllowedError: 'No se autorizó la cámara. Permití el acceso desde el icono junto a la dirección y volvé a intentarlo. También podés cargar una imagen del QR o pegar su contenido.',
    SecurityError: 'El navegador bloqueó la cámara. Abrí la dirección HTTPS autorizada de IA ERP y revisá el permiso de cámara en Safari.',
    NotFoundError: 'No se encontró una cámara. Conectá una o cargá una imagen del QR; también podés pegar su contenido.',
    NotReadableError: 'No se pudo usar la cámara. Puede estar ocupada por otra aplicación o bloqueada por el sistema. Cerrá la otra aplicación y volvé a intentar.',
    OverconstrainedError: 'La cámara no admite la configuración solicitada. Podés cargar una imagen del QR o pegar su contenido.',
    AbortError: 'Se interrumpió el acceso a la cámara. Volvé a intentarlo o cargá una imagen del QR.'
  };
  function create(elements, options) {
    const env = Object.assign({media: root.navigator && root.navigator.mediaDevices,
      Detector: root.BarcodeDetector, decode: root.jsQR, secure: root.isSecureContext,
      canvas: () => root.document.createElement('canvas'),
      image: file => root.createImageBitmap(file), timeout: 20000,
      wait: ms => new Promise(resolve => root.setTimeout(resolve, ms))}, options || {});
    let stream = null, generation = 0, detector = null, checking = false, opening = false, lastFiscalError = null;
    const e = elements;
    function message(text, error) {
      e.status.textContent = text;
      e.status.dataset.kind = error ? 'error' : 'info';
    }
    function buttons() {
      e.start.disabled = opening || !!stream;
      e.read.disabled = !stream || checking;
      e.stop.disabled = !stream && !opening;
      e.video.hidden = !stream;
    }
    function stop(announce) {
      generation++; opening = false; checking = false;
      if (stream) stream.getTracks().forEach(track => track.stop());
      stream = null; e.video.srcObject = null; buttons();
      if (announce) message('Cámara cerrada. Podés volver a abrirla cuando la necesites.');
    }
    async function selectDecoder() {
      detector = null;
      if (typeof env.Detector === 'function') {
        try {
          const formats = typeof env.Detector.getSupportedFormats === 'function' ? await env.Detector.getSupportedFormats() : ['qr_code'];
          if (formats.includes('qr_code')) detector = new env.Detector({formats: ['qr_code']});
        } catch (_) { /* use bundled decoder */ }
      }
      if (!detector && typeof env.decode !== 'function' && !env.remoteFrame && !env.remoteImage) throw new Error('No se cargó el lector QR. Recargá la página o pegá el contenido del QR para continuar.');
    }
    async function start() {
      if (opening || stream) return;
      if (!env.secure || !env.media || typeof env.media.getUserMedia !== 'function') {
        message('Esta dirección no permite usar la cámara. En el iPhone, abrí el acceso HTTPS autorizado en Safari. También podés cargar una imagen del QR o pegar su contenido.', true); return;
      }
      opening = true; const token = ++generation; buttons();
      message('Esperando permiso de cámara… Aceptá la solicitud del navegador.');
      let timer;
      try {
        await selectDecoder();
        const pending = env.media.getUserMedia({audio:false, video:{facingMode:{ideal:'environment'},width:{ideal:1920},height:{ideal:1080}}});
        pending.then(late => {if (token !== generation) late.getTracks().forEach(t => t.stop());}, () => {});
        const acquired = await Promise.race([pending, new Promise((_, reject) => {
          timer = root.setTimeout(() => reject(new Error('No se recibió respuesta al permiso de cámara. Revisá el aviso del navegador y volvé a intentarlo.')), env.timeout);
        })]);
        if (token !== generation) {acquired.getTracks().forEach(t => t.stop()); return;}
        stream = acquired; e.video.srcObject = stream;
        // Set properties as well as HTML attributes before play(), for Safari inline preview.
        e.video.muted = true; e.video.playsInline = true; e.video.hidden = false;
        stream.getVideoTracks().forEach(track => track.addEventListener('ended', () => {if (stream === acquired) {stop(false); message('Se desconectó la cámara. Volvé a abrirla o cargá una imagen del QR.', true);}}));
        await e.video.play();
        if (token !== generation) return;
        opening = false; buttons();
        message('Cámara lista. Enfocá el QR y seleccioná «Leer QR». La lectura no registra el comprobante.');
      } catch (error) {
        if (token !== generation) return;
        stop(false); message(cameraErrors[error.name] || error.message || 'No se pudo abrir la cámara.', true);
      } finally {root.clearTimeout(timer);}
    }
    async function decode(source) {
      if (detector) {
        try {
          const values = await detector.detect(source);
          if (values.length && env.validateMany) {
            try {return await env.validateMany(values.map(value => value.rawValue));}
            catch (error) {lastFiscalError=error;if(error.stage==='conflict')throw error;}
          } else {
            for (const value of values) {
              try {return env.validate ? await env.validate(value.rawValue) : value.rawValue;}
              catch (error) {lastFiscalError=error;if(error.stage==='conflict')throw error;}
            }
          }
        } catch (error) {if(error.stage==='conflict')throw error;detector = null;} // a failed native implementation must not block the fallback
      }
      if (typeof env.decode !== 'function') {if (env.remoteFrame) return null;throw new Error('No se cargó el lector alternativo. Recargá la página o pegá el contenido del QR.');}
      const width = source.videoWidth || source.width, height = source.videoHeight || source.height;
      if (!width || !height) return null;
      const ratio = Math.min(1,2600/Math.max(width,height));
      const canvas = env.canvas(); canvas.width = Math.round(width*ratio); canvas.height = Math.round(height*ratio);
      const context = canvas.getContext('2d',{willReadFrequently:true});
      context.drawImage(source,0,0,canvas.width,canvas.height);
      const pixels = context.getImageData(0,0,canvas.width,canvas.height);
      const result = env.decode(pixels.data,canvas.width,canvas.height,{inversionAttempts:'attemptBoth'});
      if (!result) return null;
      try {return env.validate ? await env.validate(result.data) : result.data;}
      catch(error){lastFiscalError=error;if(error.stage==='conflict')throw error;return null;}
    }
    function received(raw) {
      if (!raw || raw.length > 16384) throw new Error('El contenido del QR está vacío o es demasiado extenso. Usá un QR fiscal válido.');
      e.output.value = raw; e.output.dispatchEvent(new Event('input',{bubbles:true}));
      message('QR leído. Detección y decodificación completas; datos fiscales validados localmente. Seleccioná «'+(env.nextLabel || 'Leer y pasar a revisión')+'» para validar sus datos. No se contabilizó ningún comprobante.');
    }
    async function read() {
      if (!stream || checking || opening) return;
      checking = true; lastFiscalError=null; buttons(); const token = generation;
      message('Buscando el QR… Mantenelo enfocado y con buena luz.');
      try {
        for (let attempt=0; attempt<8; attempt++) {
          let result = await decode(e.video);
          if (token !== generation) return;
          if (result) {stop(false); received(result); return;}
          await env.wait(180);
        }
        if (env.remoteFrame) {
          message('Mejorando la lectura en el servidor de IA ERP… Mantené el QR enfocado.');
          const result=await env.remoteFrame(e.video);
          if (token !== generation) return;
          if (result) {stop(false);received(result);return;}
        }
        message(lastFiscalError ? lastFiscalError.message : 'No se detectó un QR legible. Acercalo, mejorá la luz y volvé a leer. También podés cargar una imagen o pegar su contenido.', true);
      } catch (error) {if (token === generation) message(error.message || 'No se pudo leer el QR.', true);}
      finally {if (token === generation) {checking = false; buttons();}}
    }
    async function image(file) {
      if (!file) return;
      stop(false);
      const token=generation;
      const supported=['image/png','image/jpeg','image/webp','image/heic','image/heif'].includes(file.type);
      const unnamedType=!file.type && /\.(png|jpe?g|webp|heic|heif)$/i.test(file.name || '');
      if (!(supported || unnamedType) || file.size > 10*1024*1024) {
        message('Cargá una imagen PNG, JPG, WebP o HEIC del QR de hasta 10 MB.', true);return;
      }
      let bitmap;
      try {
        if (env.remoteImage) {message('Leyendo el QR en el servidor de IA ERP…');const raw=await env.remoteImage(file);if (token===generation) received(raw);return;}
        await selectDecoder(); bitmap = await env.image(file);
        if (bitmap.width*bitmap.height>40000000) throw new Error('La imagen es demasiado grande. Recortá el QR o elegí una imagen más pequeña.');
        const result = await decode(bitmap);
        if (!result) throw new Error('No se detectó un QR en la imagen. Elegí una imagen nítida o pegá su contenido.');
        if (token===generation) received(result);
      } catch(error) {if (token===generation) message(error.message || 'No se pudo leer la imagen del QR.',true);}
      finally {if (bitmap && bitmap.close) bitmap.close();}
    }
    buttons();
    return {start,stop,read,image,decode};
  }
  root.ERPReceiptReader = {create};
  if (root.document) root.document.addEventListener('DOMContentLoaded', function () {
    const node = root.document.getElementById('receipt-reader'); if (!node) return;
    const e = {start:document.getElementById('scan'),read:document.getElementById('read'),stop:document.getElementById('stop-camera'),
      video:document.getElementById('video'),status:document.getElementById('scan-status'),output:document.getElementById('id_qr')};
    const endpoint=node.dataset.endpoint || '/revision/leer-qr/';
    async function request(data) {
      const controller=new AbortController();const timer=root.setTimeout(()=>controller.abort(),30000);
      try {
        const response=await fetch(endpoint,{method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':document.querySelector('[name=csrfmiddlewaretoken]').value},body:data,signal:controller.signal});
        if (response.status===403) throw new Error('La sesión venció o no tenés permiso. Recargá la página para volver a ingresar.');
        let result;
        try {result=await response.json();}catch(_){throw new Error('El servidor no devolvió una respuesta de lectura válida. Recargá la página y reintentá.');}
        if (!response.ok) {const error=new Error(result.error || 'No se pudo leer el QR.');error.stage=result.stage;throw error;}
        const summary=document.getElementById('qr-fiscal-summary');
        if(summary && result.values){
          summary.replaceChildren();
          const labels={date:'Fecha',document_type:'Comprobante',letter:'Letra',point_of_sale:'Punto de venta',number:'Número',issuer_cuit:'CUIT emisor',receiver_cuit:'CUIT receptor',currency:'Moneda',exchange_rate:'Cotización',total:'Total'};
          for(const [key,label] of Object.entries(labels))if(result.values[key]!==undefined){const row=document.createElement('p');row.textContent=label+': '+result.values[key];summary.append(row);}
          summary.hidden=false;
        }
        return result.raw;
      } catch(error) {if (error.name==='AbortError')throw new Error('La lectura tardó demasiado. Reintentá con el QR más cerca o cargá el PDF.');if(error instanceof TypeError)throw new Error('No se pudo conectar con el lector local. Revisá que IA ERP siga abierto y reintentá.');throw error;}
      finally {root.clearTimeout(timer);}
    }
    const remoteImage=file=>{const data=new FormData();data.append('image',file);return request(data);};
    const reader = create(e,{
      nextLabel:document.querySelector('#receipt-upload button[type=submit]')?.dataset.readyLabel,
      remoteImage,
      validateMany:raws=>{const data=new FormData();data.append('raws',JSON.stringify(raws));return request(data);},
      validate:raw=>{const data=new FormData();data.append('raw',raw);return request(data);},
      remoteFrame:async video=>{
        const canvas=document.createElement('canvas');const ratio=Math.min(1,2600/Math.max(video.videoWidth,video.videoHeight));
        canvas.width=Math.round(video.videoWidth*ratio);canvas.height=Math.round(video.videoHeight*ratio);
        canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height);
        const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.94));
        if (!blob)throw new Error('No se pudo capturar el QR. Cargá una imagen o el PDF.');
        return remoteImage(new File([blob],'qr-camera.jpg',{type:'image/jpeg'}));
      }
    });
    e.start.addEventListener('click',reader.start);e.read.addEventListener('click',reader.read);
    e.stop.addEventListener('click',() => reader.stop(true));
    document.getElementById('qr-image').addEventListener('change',async event => {
      const button=document.querySelector('#receipt-upload button[type=submit]');button.disabled=true;
      try {await reader.image(event.target.files[0]);} finally {button.disabled=false;}
    });
    root.addEventListener('pagehide',() => reader.stop(false));
    document.addEventListener('visibilitychange',() => {if (document.hidden) reader.stop(true);});
    document.getElementById('receipt-upload').addEventListener('submit',event => {
      if (event.defaultPrevented) return;
      reader.stop(false);const button=event.target.querySelector('button[type=submit]');
      button.disabled=true;button.textContent='Leyendo comprobante…';
      document.getElementById('receipt-progress').hidden=false;
    });
    root.addEventListener('pageshow',()=>{
      const button=document.querySelector('#receipt-upload button[type=submit]');
      button.disabled=false;button.textContent=button.dataset.readyLabel || 'Leer y pasar a revisión →';
      document.getElementById('receipt-progress').hidden=true;
    });
  });
})(typeof window !== 'undefined' ? window : globalThis);
