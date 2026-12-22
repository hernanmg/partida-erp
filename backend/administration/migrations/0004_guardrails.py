from django.db import migrations

SQL = r"""
CREATE FUNCTION erp_post_requires_operation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.posted AND NOT EXISTS(SELECT 1 FROM administration_operation WHERE journal_id=NEW.id) THEN RAISE EXCEPTION 'El asiento debe pertenecer a una operación trazable'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER erp_post_requires_operation BEFORE UPDATE ON accounting_journalentry FOR EACH ROW EXECUTE FUNCTION erp_post_requires_operation();

CREATE FUNCTION erp_cuit_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE digits text; weights integer[]:=ARRAY[5,4,3,2,7,6,5,4,3,2]; total integer:=0; expected integer; i integer; used boolean:=false;
BEGIN
 IF NEW.cuit !~ '^[0-9 -]+$' THEN RAISE EXCEPTION 'CUIT inválido'; END IF;
 digits=regexp_replace(NEW.cuit,'[^0-9]','','g');
 IF length(digits)<>11 OR digits ~ '^([0-9])\1{10}$' THEN RAISE EXCEPTION 'CUIT inválido'; END IF;
 FOR i IN 1..10 LOOP total=total+substring(digits,i,1)::integer*weights[i]; END LOOP;
 expected=11-(total%11);IF expected=11 THEN expected=0;ELSIF expected=10 THEN expected=9;END IF;
 IF right(digits,1)::integer<>expected THEN RAISE EXCEPTION 'CUIT con dígito verificador inválido'; END IF;
 IF TG_OP='UPDATE' AND regexp_replace(OLD.cuit,'[^0-9]','','g')<>digits THEN
   IF TG_TABLE_NAME='suppliers_supplier' THEN SELECT EXISTS(SELECT 1 FROM administration_document WHERE supplier_id=OLD.id) INTO used;
   ELSIF TG_TABLE_NAME='sales_customer' THEN SELECT EXISTS(SELECT 1 FROM administration_document WHERE customer_id=OLD.id) INTO used;
   ELSE SELECT EXISTS(SELECT 1 FROM administration_document WHERE company_id=OLD.id) INTO used; END IF;
   IF used THEN RAISE EXCEPTION 'No se cambia el CUIT de una contraparte con comprobantes contabilizados'; END IF;
 END IF;
 NEW.cuit=digits;RETURN NEW;
END $$;
CREATE TRIGGER erp_supplier_cuit BEFORE INSERT OR UPDATE ON suppliers_supplier FOR EACH ROW EXECUTE FUNCTION erp_cuit_guard();
CREATE TRIGGER erp_customer_cuit BEFORE INSERT OR UPDATE ON sales_customer FOR EACH ROW EXECUTE FUNCTION erp_cuit_guard();
CREATE TRIGGER erp_company_cuit BEFORE INSERT OR UPDATE ON organization_company FOR EACH ROW EXECUTE FUNCTION erp_cuit_guard();

CREATE FUNCTION erp_account_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (OLD.code<>NEW.code OR OLD.account_type<>NEW.account_type) AND EXISTS(SELECT 1 FROM accounting_journalline l JOIN accounting_journalentry j ON j.id=l.entry_id WHERE l.account_id=OLD.id AND j.posted) THEN RAISE EXCEPTION 'No se cambia código o tipo de una cuenta utilizada'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER erp_account_guard BEFORE UPDATE ON accounting_account FOR EACH ROW EXECUTE FUNCTION erp_account_guard();

CREATE FUNCTION erp_reconcile_operation() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE op administration_operation; doc administration_document; st administration_settlement; movement record; posted numeric; expected numeric;
BEGIN
 SELECT * INTO op FROM administration_operation WHERE id=NEW.id;
 IF op.journal_id IS NULL THEN RETURN NULL; END IF;
 IF op.kind='document' THEN
   SELECT * INTO doc FROM administration_document WHERE operation_id=op.id;
   SELECT coalesce(sum(l.debit-l.credit),0) INTO posted FROM accounting_journalline l JOIN accounting_account a ON a.id=l.account_id WHERE l.entry_id=op.journal_id AND a.code=CASE WHEN doc.flow='purchase' THEN '2.1.01' ELSE '1.1.05' END;
   expected=round(doc.total*doc.exchange_rate,2)*(CASE WHEN doc.flow='purchase' THEN -1 ELSE 1 END)*(CASE WHEN doc.document_type='credit' THEN -1 ELSE 1 END);
   IF posted<>expected THEN RAISE EXCEPTION 'El documento no coincide con la cuenta corriente contable'; END IF;
 ELSIF op.kind IN ('payment','collection') THEN
   SELECT * INTO st FROM administration_settlement WHERE operation_id=op.id;
   SELECT * INTO doc FROM administration_document WHERE id=st.document_id;
   SELECT coalesce(sum(l.debit-l.credit),0) INTO posted FROM accounting_journalline l JOIN accounting_account a ON a.id=l.account_id WHERE l.entry_id=op.journal_id AND a.code=CASE WHEN op.kind='payment' THEN '2.1.01' ELSE '1.1.05' END;
   expected=round(st.amount*doc.exchange_rate,2)*(CASE WHEN op.kind='payment' THEN 1 ELSE -1 END);
   IF posted<>expected THEN RAISE EXCEPTION 'La cancelación no coincide con la cuenta corriente contable'; END IF;
 ELSIF op.kind='manual' THEN
   IF EXISTS(SELECT 1 FROM accounting_journalline l JOIN accounting_account a ON a.id=l.account_id WHERE l.entry_id=op.journal_id AND (a.code LIKE '1.1.10.%' OR a.code IN ('1.1.05','2.1.01','2.1.02','2.1.04'))) THEN RAISE EXCEPTION 'Cuenta protegida fuera de su circuito'; END IF;
 END IF;
 FOR movement IN SELECT m.*,a.currency FROM administration_movement m JOIN treasury_financialaccount a ON a.id=m.account_id WHERE m.operation_id=op.id LOOP
   IF movement.currency='ARS' THEN
     SELECT coalesce(sum(l.debit-l.credit),0) INTO posted FROM accounting_journalline l JOIN accounting_account a ON a.id=l.account_id WHERE l.entry_id=op.journal_id AND a.code='1.1.10.'||movement.account_id::text;
     IF posted<>movement.amount THEN RAISE EXCEPTION 'El banco/caja no coincide con su asiento contable'; END IF;
   END IF;
 END LOOP;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER erp_reconcile AFTER INSERT OR UPDATE ON administration_operation DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION erp_reconcile_operation();
"""

class Migration(migrations.Migration):
    dependencies=[('administration','0003_settlement_reference_and_more')]
    operations=[migrations.RunSQL(SQL)]
