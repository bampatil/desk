import csv, sqlite3
con = sqlite3.connect("data/orders.db")

# Load the CSV into a temporary SQL table so we can JOIN it
con.execute("CREATE TEMP TABLE catalog (sku TEXT, unit_price REAL)")
with open("data/catalog.csv", encoding="utf-8") as f:
    con.executemany("INSERT INTO catalog VALUES (?, ?)",
                    [(r["sku"], float(r["unit_price"])) for r in csv.DictReader(f)])

rows = con.execute("""
SELECT i.order_id, i.sku, i.qty, i.unit_price AS charged,
       ROUND(CASE WHEN i.qty >= 50 THEN c.unit_price * 0.88    -- bulk rule
                  ELSE c.unit_price END, 2) AS expected
FROM order_items i JOIN catalog c USING (sku)
WHERE ABS(charged - expected) > 0.01                           -- float-safe compare
""").fetchall()
for r in rows: print(r)
print(len(rows), "mismatches")        # you should see 10