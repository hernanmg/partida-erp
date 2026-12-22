"""Private worker: password/input only through stdin, no document or password logs."""
from pathlib import Path
import sys,json,base64,os
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'receipt_runtime/python'))
sys.path.insert(0,str(ROOT/'app'))
os.environ['OMP_THREAD_LIMIT']='1'
os.environ['OMP_NUM_THREADS']='1'
if __name__=='__main__':
    try:
        request=json.loads(sys.stdin.buffer.read(15_000_000))
        from administration.receipt_engine import read_pdf, read_image, image_qrs
        if request.get('action') == 'image':
            result = image_qrs(base64.b64decode(request['image']))
        elif request.get('action') == 'document_bytes':
            data = base64.b64decode(request['document'])
            result = read_pdf(data, request.get('password', ''))
        else:
            path = Path(request['path'])
            with path.open('rb') as stream:
                signature = stream.read(5)
                if signature != b'%PDF-':
                    stream.seek(0)
                    photo = stream.read(10 * 1024 * 1024 + 1)
                    if len(photo) > 10 * 1024 * 1024:
                        raise ValueError('La fotografía supera 10 MB.')
            if signature == b'%PDF-':
                result = read_pdf(path, request.get('password', ''))
            else:
                result = read_image(photo)
        sys.stdout.buffer.write(json.dumps(result,ensure_ascii=False).encode('utf-8'))
    except ValueError as exc:
        sys.stdout.buffer.write(json.dumps({'status':'unreadable','error':str(exc)},ensure_ascii=False).encode('utf-8'))
    except Exception as exc:
        sys.stdout.buffer.write(json.dumps({'status':'error','error':'No se pudo completar la lectura local. Podés reintentar o revisar los datos manualmente.','exception':type(exc).__name__}).encode('utf-8'))
