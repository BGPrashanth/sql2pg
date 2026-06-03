SELECT o.OrderId, o.CustomerId, o.OrderDate
FROM dbo.Orders o WITH (NOLOCK)
INNER JOIN dbo.OrderItems oi WITH (NOLOCK) ON oi.OrderId = o.OrderId
WHERE o.OrderDate > GETDATE()
