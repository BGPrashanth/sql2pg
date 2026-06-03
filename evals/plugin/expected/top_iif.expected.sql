SELECT
    ProductId,
    ProductName,
    CASE WHEN Stock > 0 THEN 'In Stock' ELSE 'Out of Stock' END AS StockStatus,
    SUBSTR(Description, 1, 100) AS ShortDesc,
    STRPOS(Email, '@') AS AtPosition
FROM public.Products
ORDER BY ProductName
LIMIT 10
