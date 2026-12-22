from . import presentation as p
from django.urls import path
from . import views as v
urlpatterns=[path('',p.dashboard,name='dashboard_v1'),path('documentos/',p.documents,name='documents'),
 path('estado-local/',v.local_health,name='local_health'),path('revision/pdf/<int:pk>/',v.inbox_file,name='inbox_file'),
 path('documentos/nuevo/',v.document_create,name='document_create'),path('documentos/<int:pk>/',p.document_detail,name='document_detail'),
 path('cancelaciones/nueva/',p.settlement_create,name='settlement_create'),path('operaciones/',p.operations,name='operations'),
 path('tesoreria/',p.treasury,name='treasury_v1'),path('tesoreria/nueva/',v.financial_create,name='financial_create'),
 path('movimientos/',v.movements,name='movements'),path('transferir/',v.transfer_create,name='transfer_create'),
 path('fondos-iniciales/',v.opening_create,name='opening_create'),path('cheques/',v.cheques,name='cheques'),path('cheques/debito/',v.clearing_create,name='clearing_create'),
 path('proveedores/',v.suppliers,name='suppliers_v1'),path('proveedores/nuevo/',v.suppliers,name='supplier_create_v1'),path('proveedores/<int:pk>/',v.suppliers,name='supplier_edit_v1'),
 path('proveedores/<int:pk>/ver/',v.suppliers,name='supplier_detail_v1'),
 path('clientes/',v.customers,name='customers_v1'),path('clientes/nuevo/',v.customers,name='customer_create_v1'),path('clientes/<int:pk>/',v.customers,name='customer_edit_v1'),
 path('plan-cuentas/',v.accounts,name='accounts_v1'),path('plan-cuentas/nueva/',v.account_create,name='account_create_v1'),
 path('diario/',v.journal,name='journal_v1'),path('diario/<int:pk>/',v.journal_detail,name='journal_detail_v1'),path('mayor/',v.ledger,name='ledger'),path('diario/nuevo/',v.manual_create,name='manual_create'),
 path('revision/',p.inbox_list,name='inbox_list_v1'),path('revision/nueva/',v.inbox_create,name='inbox_create'),path('revision/<int:inbox_id>/',v.document_create,name='inbox_review_v1'),path('acceso-local/',v.demo_access,name='demo_access')]

urlpatterns += [path('pagos-cobranzas/',p.settlements,name='settlements_v11')]
urlpatterns += [path('revision/leer-qr/',v.inbox_decode_qr,name='inbox_decode_qr')]
from . import receipt_preview_views as preview
urlpatterns += [path('revision/prueba/<str:token>/',preview.result,name='receipt_preview'),path('revision/prueba/<str:token>/pdf/',preview.source,name='receipt_preview_pdf')]
