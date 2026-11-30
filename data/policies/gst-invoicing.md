# GST and Invoicing Policy

| Doc ID | Version | Effective from | Owner |
|---|---|---|---|
| GST | 1.1 | 1 April 2025 | Finance |

## GST-1. Rate
All catalog items are billed at one GST rate: **18%**.

> Assumption: in reality GST depends on each product's HSN code and can differ between items. Meridian's data uses a
> single 18% rate for every item for simplicity.

GST-1.1 GST is calculated last, on the price after all discounts (bulk and special).

## GST-2. Intra-state vs inter-state
GST-2.1 We ship from Maharashtra. For customers in Maharashtra, GST is split as 9% CGST + 9% SGST.
GST-2.2 For customers in any other state, GST is charged as 18% IGST.

## GST-3. GSTIN
GST-3.1 Invoices show the customer's GSTIN so the customer can claim input tax credit.
GST-3.2 A GSTIN has 15 characters: a 2-digit state code (for example 27 = Maharashtra, 24 = Gujarat), the 10-character
PAN, an entity number, the letter Z and a check character.
GST-3.3 If the GSTIN on an order does not match the delivery state, Finance must confirm it before invoicing.

## GST-4. Invoice timing
The tax invoice is issued on the day of dispatch. The order total shown in our system includes GST.

## GST-5. Credit notes
Refunds, delay credits and price corrections are issued as GST credit notes against the original invoice.
