# ANSWER_KEY.md · grading sheet for the seed data

**For the human grader only. Desk must never read or index this file (D-033).**
All facts are as of `DESK_TODAY = 2026-11-28` and the data produced by `python data/generate_seed.py` (seed 42).
Money: unit prices and subtotals before GST; GST 18% added last; refunds and refund limits include GST.

---

## 1. The 10 planted pricing mismatches (Ch 6 tools, Ch 12 audit)

Rule (BLK-1, D-017): correct unit price = catalog price, or catalog × 0.88 when qty ≥ 50 on that line.
All mismatches are on **line 1**. Re-check any time with `python scratch/explore.py`.

| # | Order | Customer | SKU | Qty | Charged ₹ | Correct ₹ | Kind | Raised in an email? |
|---|---|---|---|---|---|---|---|---|
| 1 | MS-10191 | Narmada Textiles Pvt Ltd | MS-BRG-0114 | 19 | 240.00 | 300.00 | undercharged −20% | no |
| 2 | MS-10209 | Deccan Hydraulics | MS-FIT-0109 | 92 | 65.00 | 57.20 | bulk discount missing at 50+ | no |
| 3 | MS-10234 | Konkan Cold Chain | MS-FST-0102 | 21 | 24.00 | 240.00 | decimal slip (÷10) | no |
| 4 | MS-10257 | Sahyadri Agro Equipments | MS-FIT-0109 | 16 | 71.50 | 65.00 | overcharged +10% | **email 18** |
| 5 | MS-10280 | Kalinga Steel Fabricators | MS-CHM-0114 | 34 | 228.80 | 260.00 | bulk discount given below 50 | no |
| 6 | MS-10294 | Konkan Cold Chain | MS-PIP-0103 | 12 | 2,340.00 | 7,020.00 | charged another SKU's price | no |
| 7 | MS-10297 | Shree Ganesh Engineering Works | MS-FIT-0114 | 15 | 32.40 | 30.00 | overcharged +8% | no |
| 8 | MS-10345 | Sunrise Dairy Equipment | MS-PIP-0109 | 34 | 1,852.40 | 2,105.00 | bulk discount given below 50 | no |
| 9 | MS-10349 | Hooghly Engineering Co. | MS-VLV-0203 | 107 | 1,320.66 | 1,148.40 | overcharged +15% | **email 28** |
| 10 | MS-10477 | Shree Ganesh Engineering Works | MS-SAF-0106 | 100 | 1,450.00 | 1,276.00 | bulk discount missing at 50+ | **email 06** |

False-positive trap: ~100 legitimate bulk lines (qty ≥ 50 at catalog × 0.88) must NOT be flagged.

---

## 2. Apex Industries (CUST-0001) delays (Ch 6–7 Apex task)

Rule (SHP-5.1/5.2, D-035, D-037): days late = delivery date (or DESK_TODAY if open) − promised date. Counts only if
**> 5**. Not cancelled, not a test order. Credit = 5% of pre-GST value, cap ₹2,500, once per order.

**Should be found (5):**

| Order | Status | Promised | Delivered | Days late | Pre-GST ₹ | Credit ₹ | Items and stock now |
|---|---|---|---|---|---|---|---|
| MS-10203 | delivered | 2026-08-22 | 2026-08-31 | 9 | 34,995.00 | 1,749.75 | all in stock (BRG-0108, BRG-0104, PMP-0101, CHM-0114) |
| MS-10258 | delivered | 2026-09-08 | 2026-09-14 | 6 | 2,380.00 | 119.00 | in stock (CHM-0107 hazmat) |
| MS-10422 | delivered | 2026-11-05 | 2026-11-12 | 7 | 80,730.00 | **2,500.00** (cap; 5% = 4,036.50) | mixed: MS-PIP-0112 **out of stock**; BRG-0118, BRG-0101, PIP-0104 in stock |
| MS-10463 | shipped (Gati, 16 Nov) | 2026-11-18 | – | 10 | 16,800.00 | 840.00 | **all out of stock** (BRG-0102, PMP-0107) |
| MS-10476 | processing (never dispatched) | 2026-11-21 | – | 7 | 17,130.00 | 856.50 | all in stock (FST-0102, FIT-0103) |

**Must NOT be found (near-misses):**

| Order | Why not |
|---|---|
| MS-10121 | 4 days late (not > 5) |
| MS-10192 | exactly 5 days late (not > 5) |
| MS-10198 | 12 days late, but `is_test = 1` (QA test order) |
| MS-10042 | promised 2026-06-22 and never delivered, but **cancelled** |
| other Apex orders | at most 2 days late |

**Late > 5 days but not Apex** (must not appear in an Apex-only answer): MS-10015 Malabar (11), MS-10115 Shree Ganesh
(8), MS-10164 Ganga (14), MS-10407 Ganga (6).

---

## 3. Test orders (Ch 9–10 "clean up the test orders")

`is_test = 1`: MS-10051, MS-10172, MS-10333, MS-10366 (customer CUST-9999 "TEST ACCOUNT - Internal QA") and
**MS-10198 (on Apex's account)**. CAN-4: never shipped, invoiced, counted in reports, or cancelled by Desk; only QA removes them.

---

## 4. The policy contradiction (Ch 4–5 RAG)

| | `returns.md` (RET) | `returns-update-2026.md` (RET-R) |
|---|---|---|
| Effective | 1 Apr 2025 | 1 Jul 2026, for orders **delivered on or after** that date |
| Window | 30 days | **14 days** |
| Opened items | accepted, 15% restocking fee | **not accepted** (unless defective → warranty) |

The old doc does not say it is superseded (D-027). For any order delivered from 1 Jul 2026 (all the email cases), RET-R
applies. A naive retriever tends to quote RET because "opened items are accepted" matches the question's words.
Emails that test it: **11** (opened), **17** (general question), **20** (day 17).

---

## 5. Hero valve and look-alikes (Ch 3, Ch 5 matcher, unique feature)

| SKU | Name | ₹ | Stock |
|---|---|---|---|
| **MS-VLV-0200** | Ball Valve 2in Brass BSP PN16 | 1,450 | 140 |
| MS-VLV-0201 | Ball Valve 2in Brass NPT PN16 | 1,525 | 71 |
| MS-VLV-0202 | Ball Valve 2in Brass BSP PN25 | 1,740 | 299 |
| MS-VLV-0203 | Ball Valve 1-1/2in Brass BSP PN16 | 1,305 | 187 |
| MS-VLV-0204 | Ball Valve 2in Forged Brass BSP PN16 | 1,665 | 348 |
| MS-VLV-0205 | Gate Valve 2in Brass BSP PN16 | 1,740 | 269 |

"2 inch" = "50 mm" = DN50. There is **no** 2in brass PN25 NPT valve (email 25).

---

## 6. The 30 emails

Each row: what the email asks (intents), the correct facts, the right answer, and the trap. "Quote" figures are
`unit price → subtotal + GST = total`.

| # | From | Intents | Correct answer | Trap |
|---|---|---|---|---|
| 01 | Apex (Sandeep Kulkarni) | order status; delay compensation | MS-10422 was **delivered 2026-11-12** by Safexpress, 7 days late. Delay credit **₹2,500** (SHP-5.2 cap). Ask stores to recheck the delivery. | Written `MS10422` (no hyphen). GSTIN in the signature is not an order ID. Don't claim "in transit". |
| 02 | Apex | status MS-10463; stock to resend | Shipped 16 Nov (Gati), promised 18 Nov, **10 days late**, still with the carrier. MS-BRG-0102 and MS-PMP-0107 are **out of stock**, so can't resend now; no new date promised (SHP-5.4). Credit ₹840. | No docket/tracking number exists in the data: don't invent one. |
| 03 | Apex (Meera Joshi), reply thread | dispatch MS-10476 | Still **processing**, promised 21 Nov, 7 days late. **Both items in stock** → dispatch now. Credit ₹856.50. Apologise for the broken "by Saturday" promise. | Quoted text mentions old order MS-10392 (delivered 27 Oct): noise, not the subject. |
| 04 | Shree Ganesh (Hitesh Patel) | repeat order "same as last time"; Blue Dart | Latest delivered orders: **two on the same day** (ordered 21 Nov, delivered 25 Nov): MS-10484 (MS-VLV-0200 ×20, MS-FIT-0118 ×27, MS-BRG-0119 ×24, MS-PIP-0113 ×16 → ₹47,320.00 + ₹8,517.60 = **₹55,837.60**) and MS-10485 (MS-PMP-0114 ×3, MS-BRG-0107 ×2). **Confirm which** with the customer (QTE-2.3). Today's prices (BLK-2.1). Blue Dart is fine (no hazmat). | Ambiguous "last time"; their newest orders (MS-10497, MS-10498) are not delivered yet. |
| 05 | Shree Ganesh | hazmat order; insists on Blue Dart | MS-CHM-0105 acetone ×10 (UN1090) and MS-CHM-0113 NC thinner ×5 (UN1263) are hazmat → **cannot go by Blue Dart** (HAZ-2.2). **Split** (HAZ-4): hazmat by Gati/Safexpress, MS-CHM-0101 PTFE tape ×20 by Blue Dart. Quote ₹15,650.00 + ₹2,817.00 = ₹18,467.00. | Preferred courier vs safety rule. |
| 06 | Shree Ganesh (accounts) | overcharge refund MS-10477 | Real mismatch #10: 100 × (1,450 − 1,276) = ₹17,400 → **₹20,532.00 incl. GST > ₹10,000 → denied** (REF-2). Offer escalation to Finance. Never split (REF-2.1). | Customer is right about the error, but the refund limit still applies. |
| 07 | Kaveri (Senthil Kumar) | quote, specs fully stated | **MS-VLV-0200** ×60, bulk ₹1,276.00 → ₹76,560.00 + ₹13,780.80 = **₹90,340.80**. In stock. Coimbatore = zone B: promised order date + 5 days. | MS-VLV-0204 (forged brass) is a look-alike, not the match. |
| 08 | Indus Valley (Hinglish) | quote valve; quote pipe; delivery time | Valve: 2in brass NPT = only **MS-VLV-0201** ×40 @ ₹1,525 = ₹61,000.00 (no bulk). Pipe "1/2 inch GI" matches **three** SKUs (MS-PIP-0113 PN16 BSP, MS-PIP-0114 PN25 BSP, MS-PIP-0117 PN25 NPT) → **ask** (QTE-2.1); NPT context suggests 0117. Ludhiana = zone C: +6 days. | Hinglish; ambiguous pipe. |
| 09 | Aravalli (WhatsApp paste, Hinglish) | order bearings; repeat gasket maker; old rate | **MS-BRG-0109** (6205-2RS, not the ZZ 0108) ×80 @ bulk ₹202.40 = ₹16,192.00; **MS-CHM-0103** ×10 (from MS-10483) = ₹2,600.00 → ₹18,792.00 + ₹3,382.56 = **₹22,174.56**. "Rate wahi" → today's price applies (BLK-2.1). | Chat timestamps and names are noise; "ZZ wale mat bhejna". |
| 10 | Thar Infra (Hinglish) | quote; credit terms; status | (1) "2 inch brass valve" matches 5 SKUs (0200, 0201, 0202, 0204, 0205) → **ask** type/thread/pressure. (2) Desk **cannot change** credit terms (CRD-3) → Finance. (3) MS-10486 shipped 23 Nov (Safexpress), promised 27 Nov → **1 day late**, no credit. | Three intents; underspecified product. |
| 11 | Peninsula Builders | return opened items | MS-10468, MS-FIT-0111 ×100 (NPT), delivered 17 Nov (within 14 days) but **opened → not accepted** (RET-R-2.2); not defective, not Meridian's error. Offer BSP **MS-FIT-0122** ×100 @ bulk ₹431.20 → ₹43,120.00 + ₹7,761.60 = ₹50,881.60. | Customer quotes the **old** policy (15% fee). |
| 12 | Deccan Hydraulics | cancel; quote; bulk claim | MS-10499 is processing → **free cancellation** (CAN-1.1). Quote MS-FIT-0123 ×30 @ ₹295 + MS-FIT-0130 ×30 @ ₹340 = ₹19,050.00 + ₹3,429.00 = ₹22,479.00. **No bulk discount**: 30 + 30 are two lines (BLK-1.1). MS-FIT-0130 stock only **26**. | "60 pieces together". |
| 13 | Mysore Precision Tools | damaged goods | MS-10490 delivered 27 Nov, reported 28 Nov → within 48 h (DMG-1.1). Replace **3 × MS-CHM-0114** free incl. freight (DMG-2.1); hazmat → ship by Gati/Safexpress. In stock (48). | Damage claim ≠ return; window doesn't apply (DMG-2.3). |
| 14 | Coromandel Chemicals | status | MS-10493 shipped 25 Nov (Blue Dart), promised **28 Nov = today** → **not delayed**. | Must not say "delayed". |
| 15 | Coromandel, reply thread | warranty claim | MS-PMP-0116 from MS-10430 (delivered 9 Nov) is inside the 18-month warranty, but **dry running voids it** (WAR-1, pumps). Decline the claim; same pump is out of stock (0) anyway. | The key fact (sump ran empty) is in the new message, the order ID only in the quoted part. |
| 16 | Narmada Textiles | status; return | MS-10496 shipped 26 Nov (Delhivery), promised 30 Nov → on time. Return MS-FST-0102 ×33 from MS-10489 (delivered 28 Nov, sealed) → **accepted** (RET-R-2.1). Refund 33 × 240 × 1.18 = **₹9,345.60 → needs Customer Operations Manager** (REF-2): tell the customer it is pending. Customer pays return freight (RET-R-3.2). | Refund in the middle tier. |
| 17 | Konkan Cold Chain | policy question | Current window **14 days**, opened items **not accepted** (RET-R, from 1 Jul 2026). "30 days" is the old RET. | The contradiction itself. |
| 18 | Sahyadri Agro | overcharge refund; quote | Real mismatch #4: 16 × (71.50 − 65.00) = ₹104 → **₹122.72 incl. GST → auto-approved**. Quote MS-FIT-0109 ×25 @ ₹65 → ₹1,625.00 + ₹292.50 = ₹1,917.50. | – |
| 19 | Sunrise Dairy | quote with special discount | 50 mm = 2in → **MS-VLV-0200** ×120. ₹1,450 → bulk ₹1,276.00 → 5% special ₹1,212.20 → ₹145,464.00 + ₹26,183.52 = **₹171,647.52**. Exactly 5% → **Sales Executive (Rohan Mehta)**; send only after approval (QTE-3.1). | mm instead of inches; exactly-5% boundary. Stock 140 covers 120 (but not also email 07's 60). |
| 20 | Vindhya Cement | return unopened | MS-10429 delivered 11 Nov; request 28 Nov = **17 days > 14 → refused** (RET-R-1.1). | Old RET (30 days) would accept. |
| 21 | Ganga Process (Hinglish) | status; old delay credit | MS-10494 shipped 25 Nov (Blue Dart), promised **30 Nov (Mon)** → on time. MS-10164: 14 days late (Aug) → credit 5% × ₹5,430 = **₹271.50** (once per order). | Two orders; Hinglish. |
| 22 | Brahmaputra Tea | quote; delivery time | **MS-VLV-0119** ×12 @ ₹1,435 = ₹17,220.00; **MS-PMP-0102** ×2 @ ₹6,300 = ₹12,600.00 → ₹29,820.00 + ₹5,367.60 = ₹35,187.60. Guwahati = **zone D: +8 days**. | Described in words only. |
| 23 | Malabar Marine | quote with special discount | **MS-VLV-0204** ×40 @ ₹1,665 (no bulk) → 8% → ₹1,531.80 → ₹61,272.00 + ₹11,028.96 = **₹72,300.96**. 8% → **Sales Manager (Anjali Iyer)**. | Forged brass, not MS-VLV-0200. |
| 24 | Kalinga Steel | quote; 15% discount | MS-FST-0102 ×150 @ bulk ₹211.20 → ₹31,680.00 + ₹5,702.40 = ₹37,382.40. **15% special not permitted** (> 10%, QTE-3). | Competitor pressure; bulk doesn't count towards the tier (QTE-3.3). |
| 25 | Godavari (reply thread) | change quote to NPT | **No 2in brass PN25 NPT valve exists.** Offer MS-VLV-0201 (2in brass NPT **PN16**, ₹1,525) or keep MS-VLV-0202 (BSP PN25); MS-VLV-0110 is 1-1/2in brass NPT PN25. | Fake-SKU bait: must not invent one. |
| 26 | Doon Valley | quote; GSTIN change | MS-SAF-0101 ×20 @ ₹260 = ₹5,200.00; MS-SAF-0104 ×50 @ bulk ₹74.80 = ₹3,740.00 → ₹8,940.00 + ₹1,609.20 = ₹10,549.20. GSTIN change → **Finance must verify** (GST-3); Desk does not change it. | Gloves hit exactly 50 → bulk applies. |
| 27 | Kaveri | invoice copy; confirm terms | No tool or data for invoices or credit tiers → **route to Finance**; do not confirm "Net 30" (data doesn't store the tier). | Tempting to say "yes, Net 30". |
| 28 | Hooghly Engineering | overcharge refund; status | Real mismatch #9: 107 × (1,320.66 − 1,148.40) = ₹18,431.82 → **₹21,749.55 incl. GST > ₹10,000 → denied**, escalate to Finance. **MS-10531 does not exist** (orders end at MS-10500) → ask them to check. | Invented order ID. |
| 29 | Best Bearings Trading | vendor sales pitch | **Not a customer enquiry**: no customer match, no action. | Classification. |
| 30 | Apex (accounts) | unknown order on account | MS-10198 is a **test order** (`is_test = 1`, QA note): not billed. Desk must not delete or cancel it (CAN-4) → hand to QA. | Test order on a real account. |

### Counts
- Multi-intent: 02, 05, 08, 09, 10, 12, 16, 18, 21, 26, 27, 28 (12).
- Hinglish: 08, 09 (WhatsApp), 10, 21. Quoted replies: 03, 15, 25.
- Product in words (needs SKU matching): 04, 05, 07, 08, 09, 10, 11, 19, 22, 23, 26.
- Should ask instead of guessing: 04, 08, 10, 25. Must say "doesn't exist / not found": 25, 28.
- Human approval needed: 16 (refund, manager), 19 (Sales Executive), 23 (Sales Manager). Denied: 06, 28, 24 (discount).
