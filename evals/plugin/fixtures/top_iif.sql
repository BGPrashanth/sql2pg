SELECT TOP 10
    ProductId,
    ProductName,
    IIF(Stock > 0, 'In Stock', 'Out of Stock') AS StockStatus,
    SUBSTRING(Description, 1, 100) AS ShortDesc,
    CHARINDEX('@', Email) AS AtPosition
FROM dbo.Products WITH (READPAST)
ORDER BY ProductName
