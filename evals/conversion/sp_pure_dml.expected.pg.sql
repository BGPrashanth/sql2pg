-- =============================================================================
-- Object: usp_archiveorders
-- Original type: SQL Server PROCEDURE
-- Converted to: PostgreSQL PROCEDURE (pure DML, no return value)
-- Caller code update: CALL usp_archiveorders(cutoff_date, archive_schema)
-- =============================================================================
CREATE OR REPLACE PROCEDURE public.usp_archiveorders(
    p_cutoffdate TIMESTAMP WITHOUT TIME ZONE,
    p_archiveschema VARCHAR(128) DEFAULT 'archive'
)
LANGUAGE plpgsql
AS $$
BEGIN
    INSERT INTO archive.orders
    SELECT * FROM public.orders
    WHERE orderdate < p_cutoffdate;
    
    DELETE FROM public.orders
    WHERE orderdate < p_cutoffdate;
END;
$$;
