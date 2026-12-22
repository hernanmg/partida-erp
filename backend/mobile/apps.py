from django.apps import AppConfig
class MobileConfig(AppConfig):
    default_auto_field='django.db.models.BigAutoField'
    name='mobile'
    verbose_name='Acceso unificado IA ERP'

    def ready(self):
        from django.db.models.signals import post_migrate
        from .business_access import sync_after_migrate
        post_migrate.connect(sync_after_migrate, dispatch_uid='iaerp.business_access.sync')
