-- =============================================================================
-- Object: usp_getactiveorders
-- Original type: SQL Server PROCEDURE
-- Converted to: PostgreSQL FUNCTION (returns result set)
-- Caller code update: SELECT * FROM usp_getactiveorders(customer_id, status_filter)
-- =============================================================================
CREATE OR REPLACE FUNCTION public.usp_getactiveorders(
    p_customerid INTEGER,
    p_statusfilter VARCHAR(50) DEFAULT NULL
)
RETURNS TABLE(
    orderid INTEGER,
    orderdate TIMESTAMP WITHOUT TIME ZONE,
    totalamount NUMERIC,
    customername VARCHAR
)
LANGUAGE plpgsql
AS $$
BEGIN
    RETURN QUERY
    SELECT 
        o.orderid,
        o.orderdate,
        o.totalamount,
        c.customername
    FROM public.orders o
    INNER JOIN public.customers c ON c.customerid = o.customerid
    WHERE o.customerid = p_customerid
      AND o.isactive = TRUE
      AND (p_statusfilter IS NULL OR o.status = p_statusfilter)
    ORDER BY o.orderdate DESC;
END;
$$;
