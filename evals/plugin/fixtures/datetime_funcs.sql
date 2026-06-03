SELECT 
    YEAR(OrderDate) AS OrderYear,
    MONTH(OrderDate) AS OrderMonth,
    DATEADD(day, 30, OrderDate) AS DueDate,
    DATEDIFF(day, OrderDate, GETDATE()) AS DaysOld,
    ISNULL(ShippedDate, GETDATE()) AS EffectiveDate,
    LEN(CustomerName) AS NameLength,
    NEWID() AS UniqueRef
FROM dbo.Orders WITH (NOLOCK)
