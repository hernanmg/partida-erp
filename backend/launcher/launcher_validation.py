import ctypes
import logging
from logging.handlers import RotatingFileHandler
import threading
import tkinter as tk
from tkinter import messagebox, simpledialog
import webbrowser

from bootstrap_validation import setup
from validation_env import HOST, WEB, PRIVATE, start_cluster, assert_target
from remote_validation import web_and_backup_lock

TITLE = 'IA ERP — Validación Myanmar SAS'
URL = f'http://{HOST}:{WEB}/inicio/'
maintenance = threading.Lock()
log = logging.getLogger('validation')
handler = RotatingFileHandler(PRIVATE / 'validation.log', encoding='utf-8', maxBytes=1000000, backupCount=2)
handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
log.addHandler(handler)
log.setLevel(logging.INFO)


def make_server():
    from django.core.wsgi import get_wsgi_application
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from waitress import create_server
    app = StaticFilesHandler(get_wsgi_application())

    def safe_app(environ, start_response):
        if environ.get('HTTP_HOST') != f'{HOST}:{WEB}' or environ.get('REMOTE_ADDR') != HOST:
            start_response('403 Forbidden', [('Content-Length','0')])
            return []
        with maintenance, web_and_backup_lock():
            return app(environ, start_response)

    return create_server(safe_app, host=HOST, port=WEB, threads=4, expose_tracebacks=False,
                         max_request_body_size=12 * 1024 * 1024, inbuf_overflow=13 * 1024 * 1024,
                         outbuf_overflow=16 * 1024 * 1024, channel_timeout=120)


def activate(username, password, database=None):
    from django.contrib.auth import get_user_model
    from django.contrib.auth.password_validation import validate_password
    from django.contrib.auth.hashers import make_password
    from validation_env import connect, DATABASE
    if username not in {'propietario', 'contadora'}:
        raise ValueError('Cuenta fuera de validaciÃ³n.')
    user = get_user_model().objects.get(username=username)
    validate_password(password, user)
    encoded = make_password(password)
    with connect(database or DATABASE, admin=True, autocommit=False) as connection:
        row = connection.execute(
            "UPDATE auth_user SET password=%s, is_active=true WHERE username=%s "
            "AND NOT is_active AND NOT is_superuser AND NOT is_staff "
            "AND left(password,1)='!' RETURNING id", (encoded, username),
        ).fetchone()
        if row is None:
            raise ValueError('Esta cuenta ya tiene una clave inicial.')
        connection.execute(
            "INSERT INTO mobile_securityevent (actor_id,action,route,detail,created_at) "
            "VALUES (%s,'local_account_activated','launcher','',CURRENT_TIMESTAMP)", (row[0],),
        )


def main():
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel.CreateMutexW(None, False, 'Local\\IAERPValidationMyanmar13')
    already_open = kernel.GetLastError() == 183
    if not handle:
        raise OSError('No se pudo reservar la ventana de validación.')
    if already_open:
        user32 = ctypes.windll.user32
        user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        user32.FindWindowW.restype = ctypes.c_void_p
        window = user32.FindWindowW(None, TITLE)
        if window:
            user32.ShowWindow(ctypes.c_void_p(window), 9)
            user32.SetForegroundWindow(ctypes.c_void_p(window))
        kernel.CloseHandle(ctypes.c_void_p(handle))
        return
    root = tk.Tk()
    root.title(TITLE)
    root.geometry('580x320')
    root.columnconfigure(0, weight=1)
    tk.Label(root, text=TITLE, font=('Segoe UI',17,'bold')).grid(row=0,pady=(20,8))
    status = tk.StringVar(value='Iniciando la base independiente…')
    tk.Label(root,textvariable=status,wraplength=530,justify='center',font=('Segoe UI',10)).grid(row=1,pady=10)
    buttons = tk.Frame(root)
    buttons.grid(row=2,pady=8)
    server = None
    server_thread = None
    account_buttons = {}

    def refresh_users():
        from django.contrib.auth import get_user_model
        from django.db import connections
        active = set(get_user_model().objects.filter(is_active=True).values_list('username', flat=True))
        for username, control in account_buttons.items():
            control.config(state='disabled' if username in active else 'normal')
        connections.close_all()
        return 'propietario' in active

    def create_password(username):
        from django.conf import settings
        from django.core.exceptions import ValidationError
        from django.db import connections
        minimum = settings.VALIDATION_PASSWORD_MIN_LENGTH
        password = simpledialog.askstring(TITLE, f'{username.capitalize()} · Elegí tu clave personal ({minimum} caracteres o más)',show='*',parent=root)
        if not password:
            return
        confirmation = simpledialog.askstring(TITLE,'Repetí la clave',show='*',parent=root)
        if password != confirmation:
            messagebox.showerror(TITLE,'Las claves deben coincidir.',parent=root)
            return
        try:
            with maintenance, web_and_backup_lock():
                activate(username,password)
            refresh_users()
            status.set(f'Cuenta activada. Ingresá como {username} con la clave que acabás de elegir.')
            root.after_idle(open_validation)
        except ValidationError as exc:
            messagebox.showerror(TITLE,'\n'.join(exc.messages),parent=root)
        except Exception as exc:
            log.error('Activation failed: %s',type(exc).__name__)
            messagebox.showerror(TITLE,'No se pudo activar la cuenta.',parent=root)
        finally:
            connections.close_all()

    def backup():
        backup_button.config(state='disabled')
        status.set('Creando y verificando el respaldo cifrado…')
        def work():
            from validation_backup import make_backup, restored_copy
            try:
                with maintenance, web_and_backup_lock():
                    path = make_backup()
                with restored_copy(path):
                    pass
                text = 'Respaldo cifrado verificado: ' + path.name
                log.info('Verified backup %s',path.name)
            except Exception as exc:
                log.error('Backup failed: %s',type(exc).__name__)
                text = 'No se pudo verificar el respaldo. Consulte el registro local.'
            def finish():
                status.set(text)
                backup_button.config(state='normal')
            try:
                root.after(0,finish)
            except RuntimeError:
                pass
        threading.Thread(target=work,daemon=False).start()

    for column,(username,label) in enumerate([('propietario','Activar mi cuenta de propietario'),('contadora','Activar contadora')]):
        control = tk.Button(buttons,text=label,command=lambda name=username: create_password(name),width=21,state='disabled')
        if username == 'propietario':
            control.config(font=('Segoe UI', 10, 'bold'), width=29)
        control.grid(row=0,column=column,padx=6,pady=4)
        account_buttons[username] = control
    def open_validation():
        if not webbrowser.open(URL):
            status.set('Abrí esta dirección en el navegador: ' + URL)

    open_button = tk.Button(buttons,text='Abrir validación',command=open_validation,width=21,state='disabled')
    open_button.grid(row=1,column=0,padx=6,pady=4)
    backup_button = tk.Button(buttons,text='Respaldar y verificar',command=backup,width=21,state='disabled')
    backup_button.grid(row=1,column=1,padx=6,pady=4)
    tk.Label(root,text='Cada persona elige su clave. La sesión se abre en este equipo.',font=('Segoe UI',10)).grid(row=3,pady=10)

    def launch():
        nonlocal server, server_thread
        try:
            start_cluster()
            assert_target()
            setup()
            server = make_server()
            server_thread = threading.Thread(target=server.run,daemon=True)
            server_thread.start()
            owner_active = refresh_users()
            open_button.config(state='normal')
            backup_button.config(state='normal')
            log.info('Validation ready at %s', URL)
            if owner_active:
                status.set('Validación disponible. Ingresá con tu cuenta y clave personal.')
                root.after_idle(open_validation)
            else:
                status.set('Primer ingreso: elegí «Activar mi cuenta de propietario» para crear tu clave personal.')
                account_buttons['propietario'].focus_set()
        except Exception as exc:
            if server:
                server.close()
            log.error('Startup failed: %s',type(exc).__name__)
            status.set('No se pudo abrir la instancia de validación. Consulte el registro local.')

    def close():
        if server:
            server.close()
        if server_thread:
            server_thread.join(timeout=2)
        log.info('Validation window closed')
        root.destroy()
    root.protocol('WM_DELETE_WINDOW',close)
    root.after(100,launch)
    try:
        root.mainloop()
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


if __name__ == '__main__':
    main()
