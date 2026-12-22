from pathlib import Path
import base64,json,logging,subprocess,sys,threading
from logging.handlers import RotatingFileHandler

ROOT=Path(__file__).resolve().parents[2]
slots=threading.BoundedSemaphore(2)
logger=logging.getLogger('ia_erp.receipts')
if not logger.handlers:
    handler=RotatingFileHandler(ROOT/'recepcion_local.log',maxBytes=1000000,backupCount=2,encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    logger.addHandler(handler);logger.setLevel(logging.INFO);logger.propagate=False

def run_worker(request,timeout=110):
    if not slots.acquire(blocking=False):
        return {'status':'busy','error':'Hay dos lecturas en curso. Esperá un momento y reintentá.'}
    try:
        flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
        done=subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('receipt_worker.py'))],
            input=json.dumps(request).encode('utf-8'),stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            timeout=timeout,creationflags=flags,cwd=ROOT,check=False)
        result=json.loads(done.stdout.decode('utf-8'))
        logger.info('read action=%s status=%s fields=%d pages=%d exception=%s',request.get('action','pdf'),result.get('status','ok'),len(result.get('values',{})),len(result.get('pages',[])),result.get('exception','none'))
        return result
    except subprocess.TimeoutExpired:
        logger.warning('read timeout action=%s',request.get('action','pdf'))
        return {'status':'timeout','error':'La lectura tardó demasiado. Usá un archivo por comprobante o una copia de menor resolución.'}
    except Exception as exc:
        logger.error('read failed exception=%s',type(exc).__name__)
        return {'status':'error','error':'No se pudo iniciar el lector local. El detalle técnico quedó registrado; podés revisar los datos manualmente.'}
    finally:slots.release()

def pdf(path,password=''):return run_worker({'action':'pdf','path':str(path),'password':password})
def document_bytes(data, password=''):
    return run_worker({'action':'document_bytes','document':base64.b64encode(data).decode('ascii'),
                       'password':password})

def image(data):return run_worker({'action':'image','image':base64.b64encode(data).decode('ascii')},timeout=25)
