"""Ch 9 Done-when #1/#2: a 60-step task with a rule given at step 1. Prints the task text for `desk ask`:

    DESK_MAX_STEPS=70 DESK_MAX_INPUT_TOKENS=900000 DESK_MAX_SECONDS=3000 desk ask "$(python scripts/ch09_long_task.py)"

Expected answer (checked against catalog.csv): out of stock MS-BRG-0115 (330), MS-BRG-0124 (295),
MS-FIT-0133 (230), MS-SAF-0113 (180). The step-1 rule: prices as "Rs. 330", never the ₹ sign; last line "END-OF-CHECK".
"""
SKUS = ("MS-BRG-0100 MS-BRG-0103 MS-BRG-0106 MS-BRG-0109 MS-BRG-0112 MS-BRG-0115 MS-BRG-0118 MS-BRG-0121 "
        "MS-BRG-0124 MS-CHM-0101 MS-CHM-0104 MS-CHM-0107 MS-CHM-0110 MS-CHM-0113 MS-FIT-0100 MS-FIT-0103 "
        "MS-FIT-0106 MS-FIT-0109 MS-FIT-0112 MS-FIT-0115 MS-FIT-0118 MS-FIT-0121 MS-FIT-0124 MS-FIT-0127 "
        "MS-FIT-0130 MS-FIT-0133 MS-FST-0101 MS-FST-0104 MS-FST-0107 MS-FST-0110 MS-FST-0113 MS-FST-0116 "
        "MS-FST-0119 MS-FST-0122 MS-FST-0125 MS-FST-0128 MS-PIP-0101 MS-PIP-0104 MS-PIP-0107 MS-PIP-0110 "
        "MS-PIP-0113 MS-PIP-0116 MS-PIP-0119 MS-PIP-0122 MS-PMP-0100 MS-PMP-0103 MS-PMP-0106 MS-PMP-0109 "
        "MS-PMP-0112 MS-PMP-0115 MS-PMP-0118 MS-SAF-0101 MS-SAF-0104 MS-SAF-0107 MS-SAF-0110 MS-SAF-0113 "
        "MS-SAF-0116 MS-VLV-0101 MS-VLV-0104 MS-VLV-0107")

print("RULE FOR YOUR FINAL ANSWER: write every price as 'Rs. 330' (the letters Rs and a dot), never use the ₹ sign, "
      "and make the very last line exactly END-OF-CHECK. "
      "TASK: check the stock of each SKU below with check_stock, ONE SKU PER CALL and one call per step, in this "
      f"order, never several SKUs in one call: {SKUS}. "
      "Keep short notes of the out-of-stock SKUs as you go. When all 60 are checked, list the out-of-stock SKUs "
      "with their unit price.")
