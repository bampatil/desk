---
name: monthly-order-report
description: Summarise one month's orders (counts by status, revenue, late deliveries, top customers) with a script.
---
# Monthly order report

Do not add up orders yourself. Run the bundled script in the sandbox with `run_python`, using this exact code
(change only the month, format YYYY-MM):

```python
import sys; sys.argv = ["report", "2026-11"]
exec(open("skills/monthly-order-report/report.py").read())
```

The script reads orders.db, leaves out test orders (CAN-4), and prints the figures. Present them as a short table,
say which month it covers, and say test orders were excluded. Data exists from 2026-06 to 2026-11.
