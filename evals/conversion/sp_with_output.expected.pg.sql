-- =============================================================================
-- Object: usp_getordertotal
-- Original type: SQL Server PROCEDURE
-- Converted to: PostgreSQL FUNCTION (has OUTPUT parameters)
-- Caller code update: SELECT total, item_count FROM usp_getordertotal(order_id)
-- =============================================================================
CREATE OR REPLACE FUNCTION public.usp_getordertotal(
    p_orderid INTEGER,
    OUT total NUMERIC(18,2),
    OUT item_count INTEGER
)
RETURNS RECORD
LANGUAGE plpgsql
AS $$
BEGIN
    SELECT 
        SUM(oi.quantity * oi.unitprice),
        COUNT(*)
    INTO total, item_count
    FROM public.orderitems oi
    WHERE oi.orderid = p_orderid;
    
    IF total IS NULL THEN
        total := 0;
    END IF;
END;
$$;
