import base64
import json

from datetime import datetime
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

from django.db import transaction

from accounting.models import Account, JournalEntry, JournalLine
from purchases.models import PurchaseInvoice
from treasury.models import TreasuryMovement


INVOICE_TYPE_MAP = {
    1: "A",
    2: "A",
    3: "A",
    6: "B",
    7: "B",
    8: "B",
    11: "C",
    12: "C",
    13: "C",
    51: "M",
    52: "M",
    53: "M",
}


def normalize_cuit(value):
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())

    if len(digits) == 11:
        return f"{digits[:2]}-{digits[2:10]}-{digits[10:]}"

    return digits


def parse_arca_qr(raw):
    raw = (raw or "").strip()

    if not raw:
        raise ValueError("El QR está vacío.")

    payload = raw

    if raw.startswith(("http://", "https://")):
        payload = (parse_qs(urlparse(raw).query).get("p") or [""])[0]

    if payload.startswith("{"):
        data = json.loads(payload)
    else:
        payload += "=" * (-len(payload) % 4)

        data = json.loads(
            base64.urlsafe_b64decode(payload).decode("utf-8")
        )

    date = data.get("fecha")

    return {
        "issuer_cuit": normalize_cuit(data.get("cuit")),
        "receiver_cuit": normalize_cuit(data.get("nroDocRec")),
        "issue_date": (
            datetime.strptime(date, "%Y-%m-%d").date()
            if date
            else None
        ),
        "invoice_type_code": data.get("tipoCmp"),
        "point_of_sale": data.get("ptoVta"),
        "invoice_number": data.get("nroCmp"),
        "currency": data.get("moneda") or "PES",
        "exchange_rate": Decimal(str(data.get("ctz") or 1)),
        "total": Decimal(str(data.get("importe") or 0)),
        "authorization_type": data.get("tipoCodAut") or "",
        "authorization_code": str(data.get("codAut") or ""),
    }


def standard_accounts():
    definitions = [
        # Activos
        ("1.1.01", "Caja y bancos", "asset"),
        ("1.1.04", "IVA Crédito Fiscal", "asset"),
        ("1.1.05", "Clientes", "asset"),
        ("1.1.06", "Valores de terceros", "asset"),

        # Pasivos comerciales / financieros
        ("2.1.01", "Proveedores", "liability"),
        ("2.1.02", "Cheques propios a pagar", "liability"),
        ("2.1.03", "IVA Débito Fiscal", "liability"),
        ("2.1.04", "eCheq a pagar", "liability"),
        ("2.1.05", "Tarjetas corporativas a pagar", "liability"),

        ("2.2.01", "Préstamos bancarios", "liability"),
        ("2.2.02", "Descubiertos bancarios", "liability"),
        ("2.2.03", "Cuenta particular socios", "liability"),

        # Resultados
        ("4.1.01", "Ventas", "income"),
        ("5.1.01", "Compras y gastos", "expense"),
        ("5.2.01", "Gastos y comisiones bancarias", "expense"),
        ("5.2.02", "Intereses financieros", "expense"),
    ]

    accounts = {}

    for code, name, account_type in definitions:
        accounts[code] = Account.objects.get_or_create(
            code=code,
            defaults={
                "name": name,
                "account_type": account_type,
                "imputable": True,
                "active": True,
            },
        )[0]

    return accounts


@transaction.atomic
def approve_incoming_invoice(item, user):
    if not item.supplier:
        raise ValueError("Debe seleccionar o crear el proveedor.")

    if not item.business_unit or not item.cost_center:
        raise ValueError(
            "Debe asignar unidad de negocio y centro de costos."
        )

    if (
        item.cost_center.business_unit_id
        and item.cost_center.business_unit_id != item.business_unit_id
    ):
        raise ValueError(
            "El centro de costos no corresponde a la unidad seleccionada."
        )

    if (
        item.project
        and item.project.business_unit_id != item.business_unit_id
    ):
        raise ValueError(
            "El proyecto no corresponde a la unidad seleccionada."
        )

    if item.point_of_sale is None or item.invoice_number is None:
        raise ValueError(
            "Falta punto de venta o número de comprobante."
        )

    if abs(item.calculated_total - item.total) > Decimal("0.01"):
        raise ValueError(
            "Neto - descuento + IVA + otros impuestos "
            "no coincide con el total."
        )

    invoice_type = INVOICE_TYPE_MAP.get(
        item.invoice_type_code,
        "A",
    )

    duplicate = PurchaseInvoice.objects.filter(
        supplier=item.supplier,
        invoice_type=invoice_type,
        point_of_sale=item.point_of_sale,
        invoice_number=item.invoice_number,
    ).first()

    if duplicate:
        item.status = "duplicate"
        item.error_message = f"Ya existe el comprobante {duplicate}."
        item.save()

        raise ValueError(item.error_message)

    invoice = PurchaseInvoice.objects.create(
        supplier=item.supplier,
        business_unit=item.business_unit,
        cost_center=item.cost_center,
        project=item.project,
        invoice_type=invoice_type,
        point_of_sale=item.point_of_sale,
        invoice_number=item.invoice_number,
        issue_date=item.issue_date,
        due_date=item.due_date,
        net_amount=item.net_amount,
        discount_amount=item.discount_amount,
        vat_amount=item.vat_amount,
        other_taxes=item.other_taxes,
        total=item.total,
        paid_amount=Decimal("0"),
        qr_data=item.qr_raw,
        notes=f"Recibida por {item.get_source_display()}",
    )

    accounts = standard_accounts()

    expense_account = (
        accounts.get(item.expense_account_code)
        or accounts["5.1.01"]
    )

    entry = JournalEntry.objects.create(
        date=item.issue_date,
        description=(
            f"Compra {invoice} - {item.supplier.business_name}"
        ),
        reference=(
            f"UN:{item.business_unit.code} "
            f"CC:{item.cost_center.code}"
        ),
        posted=True,
    )

    JournalLine.objects.create(
        entry=entry,
        account=expense_account,
        detail="Neto menos descuento y otros impuestos",
        debit=(
            item.net_amount
            - item.discount_amount
            + item.other_taxes
        ),
    )

    if item.vat_amount:
        JournalLine.objects.create(
            entry=entry,
            account=accounts["1.1.04"],
            detail="IVA Crédito Fiscal",
            debit=item.vat_amount,
        )

    JournalLine.objects.create(
        entry=entry,
        account=accounts["2.1.01"],
        detail=item.supplier.business_name,
        credit=item.total,
    )

    item.purchase_invoice = invoice
    item.status = "approved"
    item.reviewed_by = user
    item.error_message = ""
    item.save()

    return invoice


@transaction.atomic
def register_supplier_payment(payment):
    invoice = payment.purchase_invoice

    if payment.amount <= 0:
        raise ValueError("El pago debe ser mayor a cero.")

    # Evita contabilizar dos veces el mismo pago
    payment_reference = f"PAGO:{payment.pk}"

    if JournalEntry.objects.filter(reference=payment_reference).exists():
        return payment

    # Estos medios requieren un instrumento financiero asociado
    methods_with_instrument = {
        "own_check",
        "own_echeq",
        "third_party_check",
        "corporate_card",
        "bank_loan",
    }

    if payment.method in methods_with_instrument and not payment.instrument:
        raise ValueError(
            "Este medio de pago requiere un instrumento financiero."
        )

    # Un pago solamente programado o emitido todavía
    # no cancela la deuda con el proveedor
    if payment.status not in {"completed", "delivered"}:
        return payment

    if payment.amount > invoice.balance:
        raise ValueError(
            "El pago supera el saldo pendiente."
        )

    accounts = standard_accounts()

    settlement_account = None
    create_treasury_movement = False

    # ---------------------------------------------------------
    # TRANSFERENCIA / EFECTIVO
    # Hay salida inmediata de caja o banco
    # ---------------------------------------------------------
    if payment.method in {"transfer", "cash"}:
        if not payment.financial_account:
            raise ValueError(
                "Debe seleccionar la cuenta financiera utilizada."
            )

        create_treasury_movement = True

        account_code = (
            payment.financial_account.accounting_account_code
            or "1.1.01"
        )

        settlement_account = Account.objects.filter(
            code=account_code
        ).first() or accounts["1.1.01"]

    # ---------------------------------------------------------
    # CHEQUE PROPIO
    # No sale banco hasta su débito
    # ---------------------------------------------------------
    elif payment.method == "own_check":
        settlement_account = accounts["2.1.02"]

    # ---------------------------------------------------------
    # ECHEQ PROPIO
    # No sale banco hasta su vencimiento/débito
    # ---------------------------------------------------------
    elif payment.method == "own_echeq":
        settlement_account = accounts["2.1.04"]

    # ---------------------------------------------------------
    # CHEQUE DE TERCERO
    # Sale de Valores de terceros, no del banco
    # ---------------------------------------------------------
    elif payment.method == "third_party_check":
        settlement_account = accounts["1.1.06"]

    # ---------------------------------------------------------
    # TARJETA CORPORATIVA
    # Nace deuda con tarjeta
    # ---------------------------------------------------------
    elif payment.method == "corporate_card":
        settlement_account = accounts["2.1.05"]

    # ---------------------------------------------------------
    # CRÉDITO BANCARIO
    # Nace deuda financiera
    # ---------------------------------------------------------
    elif payment.method == "bank_loan":
        settlement_account = accounts["2.2.01"]

    # ---------------------------------------------------------
    # DESCUBIERTO BANCARIO
    # Hay movimiento en la cuenta bancaria
    # ---------------------------------------------------------
    elif payment.method == "overdraft":
        if not payment.financial_account:
            raise ValueError(
                "Debe seleccionar la cuenta bancaria utilizada."
            )

        create_treasury_movement = True

        account_code = (
            payment.financial_account.accounting_account_code
            or "1.1.01"
        )

        settlement_account = Account.objects.filter(
            code=account_code
        ).first() or accounts["1.1.01"]

    # ---------------------------------------------------------
    # FONDOS / APORTE DIRECTO DE SOCIO
    # ---------------------------------------------------------
    elif payment.method == "partner_funds":
        settlement_account = accounts["2.2.03"]

    else:
        raise ValueError(
            f"Medio de pago no soportado: {payment.method}"
        )

    # ---------------------------------------------------------
    # CANCELACIÓN DE DEUDA CON PROVEEDOR
    # ---------------------------------------------------------
    invoice.paid_amount += payment.amount
    invoice.save()

    # ---------------------------------------------------------
    # TESORERÍA
    # Solo cuando realmente sale dinero de caja/banco ahora
    # ---------------------------------------------------------
    if create_treasury_movement:
        TreasuryMovement.objects.create(
            date=payment.date,
            financial_account=payment.financial_account,
            movement_type="expense",
            source_type=payment.funding_source,
            instrument=payment.instrument,
            concept=(
                f"Pago {invoice} - "
                f"{invoice.supplier.business_name}"
            ),
            amount=payment.amount,
            fees_amount=payment.fees_amount,
            reference=payment.reference,
            due_date=payment.due_date,
        )

    # ---------------------------------------------------------
    # ASIENTO CONTABLE
    # ---------------------------------------------------------
    entry = JournalEntry.objects.create(
        date=payment.date,
        description=(
            f"Pago proveedor "
            f"{invoice.supplier.business_name} - "
            f"{payment.get_method_display()}"
        ),
        reference=payment_reference,
        posted=True,
    )

    # Baja Proveedores
    JournalLine.objects.create(
        entry=entry,
        account=accounts["2.1.01"],
        detail=str(invoice),
        debit=payment.amount,
    )

    # Contrapartida según el medio utilizado
    JournalLine.objects.create(
        entry=entry,
        account=settlement_account,
        detail=payment.get_method_display(),
        credit=payment.amount,
    )

    # Gastos o comisiones
    if payment.fees_amount > 0:
        JournalLine.objects.create(
            entry=entry,
            account=accounts["5.2.01"],
            detail="Gastos / comisiones del medio de pago",
            debit=payment.fees_amount,
        )

        JournalLine.objects.create(
            entry=entry,
            account=settlement_account,
            detail="Gastos / comisiones",
            credit=payment.fees_amount,
        )

    return payment    
    
@transaction.atomic
def settle_payment_instrument(instrument, settlement_date=None):
    if instrument.status == "cleared":
        return instrument

    if not instrument.financial_account:
        raise ValueError(
            "El instrumento no tiene una cuenta financiera asociada."
        )

    if settlement_date is None:
        settlement_date = instrument.due_date or instrument.issue_date

    if not settlement_date:
        raise ValueError(
            "No se puede liquidar el instrumento sin fecha."
        )

    accounts = standard_accounts()

    account_code = (
        instrument.financial_account.accounting_account_code
        or "1.1.01"
    )

    bank_account = Account.objects.filter(
        code=account_code
    ).first() or accounts["1.1.01"]

    if instrument.instrument_type == "own_echeq":
        liability_account = accounts["2.1.04"]

    elif instrument.instrument_type == "own_check":
        liability_account = accounts["2.1.02"]

    elif instrument.instrument_type == "corporate_card":
        liability_account = accounts["2.1.05"]

    elif instrument.instrument_type == "bank_loan":
        liability_account = accounts["2.2.01"]

    elif instrument.instrument_type == "overdraft":
        liability_account = accounts["2.2.02"]

    else:
        raise ValueError(
            "Este instrumento no se liquida contra una cuenta bancaria."
        )

    settlement_reference = f"LIQUIDACION:{instrument.pk}"

    if JournalEntry.objects.filter(
        reference=settlement_reference
    ).exists():
        return instrument

    TreasuryMovement.objects.create(
        date=settlement_date,
        financial_account=instrument.financial_account,
        movement_type="expense",
        source_type="own_funds",
        instrument=instrument,
        concept=f"Liquidación {instrument}",
        amount=instrument.amount,
        fees_amount=instrument.fees_amount,
        reference=instrument.number,
        due_date=instrument.due_date,
    )

    entry = JournalEntry.objects.create(
        date=settlement_date,
        description=f"Liquidación {instrument}",
        reference=settlement_reference,
        posted=True,
    )

    JournalLine.objects.create(
        entry=entry,
        account=liability_account,
        detail=str(instrument),
        debit=instrument.amount,
    )

    JournalLine.objects.create(
        entry=entry,
        account=bank_account,
        detail=instrument.financial_account.name,
        credit=instrument.amount,
    )

    if instrument.fees_amount > 0:
        JournalLine.objects.create(
            entry=entry,
            account=accounts["5.2.01"],
            detail=f"Comisiones {instrument}",
            debit=instrument.fees_amount,
        )

        JournalLine.objects.create(
            entry=entry,
            account=bank_account,
            detail="Gastos / comisiones",
            credit=instrument.fees_amount,
        )

    if instrument.interest_amount > 0:
        JournalLine.objects.create(
            entry=entry,
            account=accounts["5.2.02"],
            detail=f"Intereses {instrument}",
            debit=instrument.interest_amount,
        )

        JournalLine.objects.create(
            entry=entry,
            account=bank_account,
            detail="Intereses financieros",
            credit=instrument.interest_amount,
        )

    instrument.status = "cleared"
    instrument.save()

    return instrument