import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pypdf import PdfReader
from suppliers.models import Supplier


MONEY = r"([0-9][0-9\.\s]*,[0-9]{2}|[0-9][0-9,]*\.[0-9]{2})"


def parse_money(value):
    if value is None:
        return None
    value = value.strip().replace(" ", "")
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    else:
        value = value.replace(",", "")
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def extract_pdf_text(file_path):
    reader = PdfReader(str(file_path))
    parts = []
    for page in reader.pages:
        text = page.extract_text() or ""
        parts.append(text)
    return "\n".join(parts)


def first_money(text, patterns):
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.I | re.M)
        if match:
            return parse_money(match.group(1))
    return None


def extract_cuit(text):
    matches = re.findall(r"\b(?:20|23|24|27|30|33|34)[- ]?\d{8}[- ]?\d\b", text)
    return matches[0].replace(" ", "-") if matches else ""


def analyze_invoice_pdf(file_path):
    text = extract_pdf_text(file_path)
    normalized = " ".join(text.split())

    net = first_money(normalized, [
        rf"(?:neto\s+gravado|subtotal\s+neto|importe\s+neto)\s*[:$]?\s*{MONEY}",
        rf"(?:subtotal)\s*[:$]?\s*{MONEY}",
    ])

    vat_21 = first_money(normalized, [
        rf"(?:iva\s*21(?:,00)?\s*%|iva\s+al\s+21\s*%)\s*[:$]?\s*{MONEY}",
    ]) or Decimal("0")

    vat_105 = first_money(normalized, [
        rf"(?:iva\s*10[,\.]5\s*%|iva\s+al\s+10[,\.]5\s*%)\s*[:$]?\s*{MONEY}",
    ]) or Decimal("0")

    vat_27 = first_money(normalized, [
        rf"(?:iva\s*27(?:,00)?\s*%|iva\s+al\s+27\s*%)\s*[:$]?\s*{MONEY}",
    ]) or Decimal("0")

    vat = vat_21 + vat_105 + vat_27

    perceptions = Decimal("0")
    perception_patterns = [
        rf"(?:percepci[oó]n\s+iva)\s*[:$]?\s*{MONEY}",
        rf"(?:percepci[oó]n\s+iibb|ingresos\s+brutos)\s*[:$]?\s*{MONEY}",
        rf"(?:impuestos?\s+internos?)\s*[:$]?\s*{MONEY}",
        rf"(?:otros\s+tributos|otros\s+impuestos)\s*[:$]?\s*{MONEY}",
    ]
    for pattern in perception_patterns:
        amount = first_money(normalized, [pattern])
        if amount:
            perceptions += amount

    total = first_money(normalized, [
        rf"(?:importe\s+total|total\s+a\s+pagar|total)\s*[:$]?\s*{MONEY}",
    ])

    cuit = extract_cuit(normalized)
    supplier = None
    if cuit:
        digits = "".join(ch for ch in cuit if ch.isdigit())
        candidates = [cuit, f"{digits[:2]}-{digits[2:10]}-{digits[10:]}", digits]
        supplier = Supplier.objects.filter(cuit__in=candidates).first()

    confidence = 0
    if total is not None:
        confidence += 30
    if net is not None:
        confidence += 25
    if vat > 0:
        confidence += 25
    if cuit:
        confidence += 10
    if supplier:
        confidence += 10

    return {
        "text": text,
        "issuer_cuit": cuit,
        "supplier": supplier,
        "net_amount": net,
        "vat_amount": vat,
        "other_taxes": perceptions,
        "total": total,
        "confidence": min(confidence, 100),
    }
