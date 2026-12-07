"""Monthly order report. Runs inside the sandbox: python report.py YYYY-MM (reads orders.db in the working folder)."""
import sqlite3
import sys

month = sys.argv[1] if len(sys.argv) > 1 else "2026-11"
con = sqlite3.connect("orders.db")
where = "FROM orders o JOIN customers c USING (customer_id) WHERE o.is_test = 0 AND substr(o.order_date, 1, 7) = ?"

n, revenue = con.execute(f"SELECT COUNT(*), COALESCE(SUM(total_incl_gst), 0) {where}", (month,)).fetchone()
tests = con.execute("SELECT COUNT(*) FROM orders WHERE is_test = 1 AND substr(order_date, 1, 7) = ?", (month,)).fetchone()[0]
print(f"Month {month}: {n} orders (test orders left out: {tests}), revenue incl. GST Rs {revenue:,.2f}"
      + (f", average Rs {revenue / n:,.2f}" if n else ""))
print("By status:", dict(con.execute(f"SELECT status, COUNT(*) {where} GROUP BY status ORDER BY 2 DESC", (month,))))
late = con.execute(f"SELECT COUNT(*) {where} AND o.delivery_date > o.promised_date", (month,)).fetchone()[0]
print(f"Delivered late: {late}")
print("Top 5 customers by value:")
for name, value, count in con.execute(f"SELECT c.name, SUM(total_incl_gst), COUNT(*) {where} "
                                      "GROUP BY c.name ORDER BY 2 DESC LIMIT 5", (month,)):
    print(f"  {name}: Rs {value:,.2f} ({count} orders)")
