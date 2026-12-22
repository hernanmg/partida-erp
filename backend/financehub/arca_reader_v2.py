import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pypdf import PdfReader
from suppliers.models import Supplier


ARCA_TYPE_CODES = {
    1: "A", 2: "A", 3: "A",
    6: "B", 7: "B", 8: "B",
    11: "C", 12: "C", 13: "C",
    51: "M", 52: "M", 53: "M",
}


def money(value):
    if value is None:
        return None
    value = str(value).strip().replace("$", "").replace(" ", "")
    if not value:
        return None
    if "," in value:
        value = value.replace(".", "").replace(",", ".")
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def formatted_cuit(digits):
    digits = "".join(ch for ch in str(digits or "") if ch.isdigit())
    if len(digits) == 11:
        return f"{digits[:2]}-{digits[2:10]}-{digits[10:]}"
    return digits


def first_page_text(file_path):
    reader = PdfReader(str(file_path))
    if not reader.pages:
        raise ValueError("El PDF no contiene páginas.")
    return reader.pages[0].extract_text() or ""


def lines(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


def find_date(values):
    for value in values:
        match = re.fullmatch(r"\d{2}/\d{2}/\d{4}", value)
        if match:
            return datetime.strptime(value, "%d/%m/%Y").date()
    return None


def find_invoice_type(text):
    code_match = re.search(r"COD\.?\s*0*(\d{1,3})", text, flags=re.I)
    if code_match:
        code = int(code_match.group(1))
        return code, ARCA_TYPE_CODES.get(code, "")

    patterns = [
        (r"\bFACTURA\s+A\b", 1, "A"),
        (r"\bFACTURA\s+B\b", 6, "B"),
        (r"\bFACTURA\s+C\b", 11, "C"),
        (r"\bFACTURA\s+M\b", 51, "M"),
        (r"\bFAR\b", 1, "A"),
        (r"\bFBR\b", 6, "B"),
        (r"\bFCR\b", 11, "C"),
    ]

    for pattern, code, letter in patterns:
        if re.search(pattern, text, flags=re.I):
            return code, letter

    return None, ""


def find_point_and_number(text):
    patterns = [
        r"Punto\s+de\s+Venta:\s*(?:Comp\.\s*Nro:\s*)?0*(\d+)\s*[-–]\s*0*(\d+)",
        r"Punto\s+de\s+Venta:\s*0*(\d+).*?Comp\.\s*Nro:\s*0*(\d+)",
        r"N(?:Âº|º|°|ro\.?|o)?\s*:\s*0*(\d+)\s*[-–]\s*0*(\d+)",
    ]

    for pattern in patterns:
        match = re.search(pattern, text, flags=re.I | re.S)
        if match:
            return int(match.group(1)), int(match.group(2))

    return None, None


def find_issuer(lines_list, text):
    def clean_name(name):
        if not name:
            return ""
        name = name.strip()
        name = re.sub(r"^\s*de\s+", "", name, flags=re.I)
        return name.strip()

    # ARCA suele colocar la razón social después de
    # ORIGINAL / DUPLICADO / TRIPLICADO.
    for index, value in enumerate(lines_list):
        if value.upper() in {"ORIGINAL", "DUPLICADO", "TRIPLICADO"}:
            if index + 1 < len(lines_list):
                candidate = clean_name(lines_list[index + 1])
                if candidate:
                    return candidate

    # Alternativa: buscar el rótulo Razón Social.
    match = re.search(r"Raz[oóÃ³]n\s+Social:\s*(.+)", text, flags=re.I)
    if match:
        candidate = clean_name(match.group(1))
        if candidate:
            return candidate

    # Última alternativa: detectar denominaciones societarias.
    match = re.search(
        r"^\s*([A-ZÁÉÍÓÚÑ0-9][A-ZÁÉÍÓÚÑ0-9\s\.\-&]+(?:S\.?A\.?|S\.?R\.?L\.?|S\.?A\.?S\.?))\s*$",
        text,
        flags=re.I | re.M,
    )
    if match:
        return clean_name(match.group(1))

    return ""


def find_cuits(lines_list):
    standalone = []
    for value in lines_list:
        digits = "".join(ch for ch in value if ch.isdigit())
        if len(digits) == 11 and re.fullmatch(r"[\d\-\s]+", value):
            standalone.append(digits)

    issuer = standalone[0] if standalone else ""
    receiver = ""

    # Receiver commonly appears after a literal CUIT label in ARCA PDFs.
    for index, value in enumerate(lines_list):
        if value.upper().startswith("CUIT:"):
            inline = "".join(ch for ch in value if ch.isdigit())
            if len(inline) == 11:
                receiver = inline
                continue
            for candidate in lines_list[index + 1:index + 8]:
                digits = "".join(ch for ch in candidate if ch.isdigit())
                if len(digits) == 11:
                    receiver = digits
                    break

    if not receiver and len(standalone) > 1:
        receiver = standalone[-1]

    return formatted_cuit(issuer), formatted_cuit(receiver)


def numeric_only_amounts(values):
    result = []
    regex = re.compile(r"^-?\d{1,3}(?:\.\d{3})*,\d{2}$|^-?\d+,\d{2}$")
    for value in values:
        if regex.fullmatch(value):
            parsed = money(value)
            if parsed is not None:
                result.append(parsed)
    return result


def find_totals(lines_list, text, invoice_letter):
    def labeled(label):
        match = re.search(
            rf"{label}\s*:?\s*\$?\s*([0-9][0-9\.\s]*,[0-9]{{2}})",
            text,
            flags=re.I,
        )
        return money(match.group(1)) if match else None

    subtotal = labeled(r"(?:Subtotal|Importe\s+Neto|Neto\s+Gravado)")
    other = labeled(r"(?:Importe\s+Otros\s+Tributos|Otros\s+Tributos)")
    total = labeled(r"(?:Importe\s+Total|Total\s+a\s+Pagar)")

    # Descuento / bonificación.
    # Exigimos encontrar el signo $ para no confundir el porcentaje 8,00%
    # con el importe del descuento.
    discount_match = re.search(
        r"(?:Descuento|Bonificaci[oóÃ³]n).*?\$\s*([0-9][0-9\.\s]*,[0-9]{2})",
        text,
        flags=re.I | re.S,
    )
    discount = (
        money(discount_match.group(1))
        if discount_match
        else Decimal("0")
    )

    # Algunos PDF de ARCA colocan los importes antes de sus etiquetas.
    label_index = next(
        (
            i
            for i, value in enumerate(lines_list)
            if value.lower().startswith("subtotal")
        ),
        None,
    )

    if label_index is not None and (subtotal is None or total is None):
        window = lines_list[max(0, label_index - 8):label_index]
        amounts = numeric_only_amounts(window)

        if len(amounts) >= 3:
            trio = amounts[-3:]
            inferred_other, inferred_subtotal, inferred_total = trio

            if inferred_total >= inferred_subtotal:
                if other is None:
                    other = inferred_other
                if subtotal is None:
                    subtotal = inferred_subtotal
                if total is None:
                    total = inferred_total
            else:
                if total is None:
                    total = max(trio)
                if other is None:
                    other = min(trio)
                if subtotal is None:
                    subtotal = total - other

    # Factura C no discrimina IVA.
    if invoice_letter == "C":
        vat = Decimal("0")

        if other is None:
            other = Decimal("0")

        if subtotal is None and total is not None:
            subtotal = total - other

        return (
            subtotal,
            vat,
            other,
            total,
            discount,
        )

    # IVA discriminado.
    vat_values = []

    for rate in ("21", r"10[,.]5", "27"):
        match = re.search(
            rf"IVA\s*(?:al\s*)?{rate}\s*%?\s*:?.*?\$\s*"
            rf"([0-9][0-9\.\s]*,[0-9]{{2}})",
            text,
            flags=re.I | re.S,
        )

        if match:
            parsed = money(match.group(1))
            if parsed is not None:
                vat_values.append(parsed)

    vat = sum(vat_values, Decimal("0"))

    if other is None:
        other = Decimal("0")

    if subtotal is None and total is not None:
        subtotal = total - vat - other + discount

    return (
        subtotal,
        vat,
        other,
        total,
        discount,
    )

def find_cae(lines_list, text):
    candidates = []
    for value in lines_list:
        digits = "".join(ch for ch in value if ch.isdigit())
        if len(digits) == 14:
            candidates.append(digits)
    return candidates[-1] if candidates else ""


def find_cae_due_date(lines_list):
    # CAE due date is normally the last date on the original page.
    dates = []
    for value in lines_list:
        if re.fullmatch(r"\d{2}/\d{2}/\d{4}", value):
            dates.append(datetime.strptime(value, "%d/%m/%Y").date())
    return dates[-1] if len(dates) > 1 else None


def find_supplier(cuit):
    if not cuit:
        return None
    digits = "".join(ch for ch in cuit if ch.isdigit())
    variants = [digits, formatted_cuit(digits)]
    return Supplier.objects.filter(cuit__in=variants).first()


def analyze_arca_pdf(file_path):
    text = first_page_text(file_path)
    if not text.strip():
        raise ValueError("El PDF no contiene texto digital; necesita OCR.")

    values = lines(text)
    type_code, type_letter = find_invoice_type(text)
    point, number = find_point_and_number(text)
    issuer_name = find_issuer(values, text)
    issuer_cuit, receiver_cuit = find_cuits(values)
    issue_date = find_date(values)
    net, vat, other, total, discount = find_totals(values, text, type_letter)
    cae = find_cae(values, text)
    cae_due_date = find_cae_due_date(values)
    supplier = find_supplier(issuer_cuit)

    confidence = 0
    for field, score in [
        (issuer_cuit, 15),
        (issuer_name, 10),
        (issue_date, 10),
        (type_code, 10),
        (point, 10),
        (number, 10),
        (total, 15),
        (cae, 10),
        (net is not None, 10),
    ]:
        if field:
            confidence += score

    return {
        "issuer_name": issuer_name,
        "issuer_cuit": issuer_cuit,
        "receiver_cuit": receiver_cuit,
        "supplier": supplier,
        "issue_date": issue_date,
        "invoice_type_code": type_code,
        "invoice_letter": type_letter,
        "point_of_sale": point,
        "invoice_number": number,
        "net_amount": net,
        "vat_amount": vat,
        "other_taxes": other,
        "discount_amount": discount,
        "total": total,
        "authorization_code": cae,
        "authorization_type": "E",
        "cae_due_date": cae_due_date,
        "confidence": min(confidence, 100),
        "raw_text": text,
    }
