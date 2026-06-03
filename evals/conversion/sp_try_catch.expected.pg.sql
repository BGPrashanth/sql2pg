-- =============================================================================
-- Object: usp_transferfunds
-- Original type: SQL Server PROCEDURE
-- Converted to: PostgreSQL PROCEDURE (pure DML, no return value)
-- Caller code update: CALL usp_transferfunds(from_account, to_account, amount)
-- Changes: TRY/CATCH → EXCEPTION block, RAISERROR → RAISE EXCEPTION,
--          @@ROWCOUNT → GET DIAGNOSTICS, BEGIN/COMMIT TRANSACTION → removed
-- =============================================================================
CREATE OR REPLACE PROCEDURE public.usp_transferfunds(
    p_fromaccount INTEGER,
    p_toaccount INTEGER,
    p_amount NUMERIC(18,2)
)
LANGUAGE plpgsql
AS $$
DECLARE
    _row_count INTEGER;
BEGIN
    UPDATE public.accounts SET balance = balance - p_amount WHERE accountid = p_fromaccount;
    UPDATE public.accounts SET balance = balance + p_amount WHERE accountid = p_toaccount;
    
    GET DIAGNOSTICS _row_count = ROW_COUNT;
    IF _row_count = 0 THEN
        RAISE EXCEPTION 'Account not found';
    END IF;

EXCEPTION WHEN OTHERS THEN
    RAISE EXCEPTION '%', SQLERRM;
END;
$$;
