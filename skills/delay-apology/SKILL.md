---
name: delay-apology
description: Write the apology email for a customer's late orders, with SHP-5.2 delay credits and current stock.
---
# Delay apology (policy SHP-5.2 / SHP-5.3)

1. `find_orders(customer, min_days_late=6)`: "more than 5 days late" means 6 or more. Leave out cancelled orders;
   test orders are already left out.
2. `delay_credits(order_ids=[...all of them in ONE call])`. Never compute a credit yourself. Check each result's
   `customer` field matches this customer.
3. `get_orders` for the same IDs, then `check_stock(skus=[...all SKUs in ONE call])`.
4. SHP-5.3 says the message must: apologise, give each order's current status, say whether the delayed items are in
   stock now, and state the delay credit.
5. `draft_email` ONE email to the customer: a short apology, then one line per order
   (order ID · status · days late · credit ₹ · in stock / out of stock), the total credit, and
   "Credits are issued as a GST credit note (Shipping and Delivery Policy SHP-5.2, GST-5)".
   Cite policies by name and clause, never by a file handle.
6. Finish by saying the email is a DRAFT for a person to review and send.
