-- E49.2 AP request replay: persist a tenant-scoped key and canonical request fingerprint.
-- The partial unique index is the final arbiter; the service takes a transaction advisory lock so
-- a same-key retry waits for the first request and then reads its committed result.
ALTER TABLE fin.ap_document ADD COLUMN IF NOT EXISTS idempotency_key varchar(200);
ALTER TABLE fin.ap_document ADD COLUMN IF NOT EXISTS request_fingerprint varchar(64);

CREATE UNIQUE INDEX IF NOT EXISTS ap_document_idempotency_uniq
    ON fin.ap_document (tenant_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid = 'fin.ap_document'::regclass
           AND conname = 'ap_document_request_fingerprint_chk'
    ) THEN
        ALTER TABLE fin.ap_document
            ADD CONSTRAINT ap_document_request_fingerprint_chk
            CHECK (
                (idempotency_key IS NULL AND request_fingerprint IS NULL)
                OR (
                    idempotency_key IS NOT NULL
                    AND length(btrim(idempotency_key)) BETWEEN 1 AND 200
                    AND request_fingerprint IS NOT NULL
                    AND request_fingerprint ~ '^[0-9a-f]{64}$'
                )
            );
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION fin.assert_ap_document_idempotency_immutable() RETURNS trigger AS $$
BEGIN
    IF NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
       OR NEW.request_fingerprint IS DISTINCT FROM OLD.request_fingerprint THEN
        RAISE EXCEPTION 'FIN-AP-IMMUTABLE: an AP document idempotency key and request fingerprint cannot be changed'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ap_document_idempotency_immutable ON fin.ap_document;
CREATE TRIGGER trg_ap_document_idempotency_immutable
    BEFORE UPDATE ON fin.ap_document
    FOR EACH ROW EXECUTE FUNCTION fin.assert_ap_document_idempotency_immutable();
