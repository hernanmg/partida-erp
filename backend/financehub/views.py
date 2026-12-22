from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404,redirect,render
from .forms import IncomingInvoiceReviewForm,IncomingInvoiceUploadForm,SupplierPaymentForm
from .models import IncomingInvoice,SupplierPayment
from .services import approve_incoming_invoice,parse_arca_qr,register_supplier_payment
from .pdf_enrichment import enrich_from_uploaded_pdf
@login_required
def inbox_list(request): return render(request,'financehub/inbox_list.html',{'items':IncomingInvoice.objects.select_related('supplier','business_unit','cost_center')})
@login_required
def inbox_create(request):
    form = IncomingInvoiceUploadForm(
        request.POST or None,
        request.FILES or None,
    )

    if form.is_valid():
        item = form.save(commit=False)

        if item.file:
            item.original_name = item.file.name

        item.save()

        # Lee el PDF y crea/asigna automáticamente el proveedor.
        item = enrich_from_uploaded_pdf(item)

        # Completa o valida con el QR, cuando exista.
        if item.qr_raw:
            try:
                parsed = parse_arca_qr(item.qr_raw)

                for key, value in parsed.items():
                    setattr(item, key, value)

                item.status = "parsed"
                item.confidence = max(item.confidence or 0, 95)
                item.save()

            except Exception as exc:
                item.status = "review"
                item.error_message = (
                    f"{item.error_message or ''} Error QR: {exc}"
                ).strip()
                item.save()

        return redirect("invoice_inbox_review", pk=item.pk)

    return render(
        request,
        "financehub/inbox_create.html",
        {"form": form},
    )
@login_required
def inbox_review(request,pk):
 item=get_object_or_404(IncomingInvoice,pk=pk); form=IncomingInvoiceReviewForm(request.POST or None,instance=item)
 if request.method=='POST' and form.is_valid():
  item=form.save()
  if 'approve' in request.POST:
   try: approve_incoming_invoice(item,request.user); messages.success(request,'Factura aprobada, contabilizada e incorporada a compras.'); return redirect('invoice_inbox_list')
   except Exception as exc: messages.error(request,str(exc))
  else: item.status='review'; item.reviewed_by=request.user; item.save(); messages.success(request,'Revisión guardada.'); return redirect('invoice_inbox_list')
 return render(request,'financehub/inbox_review.html',{'form':form,'item':item})
@login_required
def payment_list(request): return render(request,'financehub/payment_list.html',{'payments':SupplierPayment.objects.select_related('purchase_invoice__supplier','financial_account')})
@login_required
def payment_create(request):
 form=SupplierPaymentForm(request.POST or None)
 if form.is_valid():
  p=form.save(commit=False)
  try: register_supplier_payment(p); p.save(); messages.success(request,'Pago registrado, imputado y contabilizado.'); return redirect('supplier_payment_list')
  except Exception as exc: messages.error(request,str(exc))
 return render(request,'financehub/payment_form.html',{'form':form})
