SELECT o.OrderId, o.CustomerId, o.OrderDate
FROM public.Orders o
INNER JOIN public.OrderItems oi ON oi.OrderId = o.OrderId
WHERE o.OrderDate > NOW()
