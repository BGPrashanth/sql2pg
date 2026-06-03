SELECT 
    EXTRACT(YEAR FROM OrderDate)::INTEGER AS OrderYear,
    EXTRACT(MONTH FROM OrderDate)::INTEGER AS OrderMonth,
    (OrderDate + INTERVAL '30 day') AS DueDate,
    EXTRACT(DAY FROM (NOW() - OrderDate)) AS DaysOld,
    COALESCE(ShippedDate, NOW()) AS EffectiveDate,
    LENGTH(CustomerName) AS NameLength,
    gen_random_uuid() AS UniqueRef
FROM public.Orders
