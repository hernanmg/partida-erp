import hashlib
import json
from pathlib import Path
import sys
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from validation_env import PRIVATE,crypt

def material():
    approval=json.loads((PRIVATE/'remote-validation-approved.json').read_text(encoding='utf-8'))
    if datetime.fromisoformat(approval['approved_until'])<=datetime.now(timezone.utc):
        raise ValueError('La autorización remota está vencida. Solicitá asistencia técnica.')
    if (PRIVATE/'remote-contadora-totp.dpapi').exists():
        raise ValueError('Ya hay un factor confirmado. No se muestra el código de activación anterior.')
    packet=json.loads(crypt((PRIVATE/'contadora-recovery-current.dpapi').read_bytes(),decrypt=True))
    if hashlib.sha256(packet['code'].encode()).hexdigest()!=approval['enrollment_sha256']:
        raise ValueError('Este código ya fue sustituido. Solicitá asistencia técnica.')
    return packet['code'],approval['host']

def main():
    import tkinter as tk
    from tkinter import messagebox
    root=tk.Tk();root.title('IA ERP — Activación privada de contadora');root.geometry('620x340')
    if '--self-test' in sys.argv:
        root.withdraw();code,host=material();assert len(code)>=24 and host.endswith('.ts.net');root.destroy()
        print('PRIVATE_ENROLLMENT_VIEW_READY');return
    try:code,host=material()
    except (OSError,ValueError,KeyError):
        messagebox.showinfo('Activación','La invitación ya no está disponible o el factor ya fue confirmado. Consultá el estado de recuperación.');root.destroy();return
    tk.Label(root,text='Código privado de activación',font=('Segoe UI',18,'bold')).pack(pady=16)
    tk.Label(root,text='Entregalo únicamente a la contadora por un canal privado.\nNo es su contraseña ni el código de seis dígitos del celular.',font=('Segoe UI',11)).pack(pady=8)
    entry=tk.Entry(root,font=('Consolas',14),justify='center',width=42,show='•');entry.insert(0,code);entry.configure(state='readonly');entry.pack(pady=12)
    shown=False
    def toggle():
        nonlocal shown
        shown=not shown;entry.configure(show='' if shown else '•')
    def copy():
        root.clipboard_clear();root.clipboard_append(code);status.set('Copiado. Compartilo en privado y luego cerrá esta ventana.')
    tk.Button(root,text='Mostrar / ocultar',command=toggle,width=23).pack(pady=3)
    tk.Button(root,text='Copiar código de activación',command=copy,width=30).pack(pady=3)
    tk.Label(root,text='Ingreso de ella: https://'+host+'/entrar/',wraplength=590).pack(pady=10)
    status=tk.StringVar(value='El código deja de servir al completar el enrolamiento.');tk.Label(root,textvariable=status,wraplength=590).pack()
    root.mainloop()

if __name__=='__main__':main()
