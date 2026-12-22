import uuid
from django.db import models
from django.conf import settings

class ReceiptEnvelope(models.Model):
    ORIGINS=[('desktop','Archivo · computadora'),('mobile','Archivo · celular'),('camera','Cámara del celular'),('share','Compartido desde otra aplicación'),('qr','Lectura QR')]
    inbox=models.OneToOneField('administration.InboxItem',on_delete=models.PROTECT,related_name='envelope')
    request_key=models.UUIDField(default=uuid.uuid4,unique=True)
    origin=models.CharField(max_length=15,choices=ORIGINS,default='desktop')
    uploaded_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    received_at=models.DateTimeField(auto_now_add=True)
    original_name=models.CharField(max_length=160,blank=True)
    content_type=models.CharField(max_length=60,blank=True)
    sha256=models.CharField(max_length=64)
    processing_state=models.CharField(max_length=20,default='review')
    expires_at=models.DateTimeField(null=True,blank=True)
    class Meta:
        permissions=[('receive_receipt','Recibir comprobantes'),('review_receipt','Revisar y proponer datos'),('approve_receipt','Aprobar y contabilizar comprobantes'),('view_all_receipts','Consultar toda la bandeja'),('view_management','Consultar panel e informes'),('view_treasury','Consultar tesorería'),('register_settlement','Registrar pagos y cobranzas'),('view_accounting','Consultar libros contables'),('post_journal','Registrar ajustes y maestros contables'),('manage_contacts','Administrar proveedores y clientes')]
    @property
    def state_label(self):
        if self.inbox.document_id:return 'Contabilizado'
        return {'review':'Pendiente de revisión','expired':'Prueba finalizada','error':'Revisar lectura'}.get(self.processing_state,'Pendiente de revisión')

class SecurityEvent(models.Model):
    actor=models.ForeignKey(settings.AUTH_USER_MODEL,null=True,on_delete=models.SET_NULL)
    receipt=models.ForeignKey(ReceiptEnvelope,null=True,on_delete=models.SET_NULL)
    action=models.CharField(max_length=40)
    route=models.CharField(max_length=80,blank=True)
    detail=models.CharField(max_length=240,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:ordering=['-created_at']
