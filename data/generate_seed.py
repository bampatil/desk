"""
generate_seed.py: builds the synthetic seed data for Meridian Supply Co.

Creates (overwrites):
  data/catalog.csv   ~200 products
  data/orders.db     SQLite with 3 tables: customers, orders, order_items

Run from the project root:
  python data/generate_seed.py

Deterministic: fixed random seed, so every run produces identical data.
No network, no API calls. Standard library only.

At the end it re-reads its own output and prints every planted trap,
so data/ANSWER_KEY.md can be checked against real numbers.
"""
import csv
import random
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

# ---------------------------------------------------------------- settings
SEED = 42
DATA_DIR = Path(__file__).parent
CATALOG_CSV = DATA_DIR / "catalog.csv"
ORDERS_DB = DATA_DIR / "orders.db"

TODAY = date(2026, 11, 28)     # the data's "as-of" date. Fixed, so delays never drift.
                               # MUST equal DESK_TODAY in .env: Desk reads that, never datetime.now() (D-035)
START = date(2026, 6, 1)       # first possible order date
N_ORDERS = 500
FIRST_ORDER_NO = 10001         # MS-10001 ... MS-10500 (so MS-10422 exists)

GST_RATE = 0.18                # order totals include 18% GST
BULK_QTY = 50                  # policies/bulk-pricing.md: a line with qty >= 50 ...
BULK_DISCOUNT = 0.12           # ... gets 12% off the unit price

random.seed(SEED)              # THE line that makes the data reproducible
sys.stdout.reconfigure(encoding="utf-8")   # so ₹ prints on a Windows console


def r5(x):
    """Round a rupee price to the nearest ₹5 (always half-up, unlike Python's round())."""
    return max(5, int(x / 5 + 0.5) * 5)


def spec_str(d):
    """{'size': '2in', 'material': 'Brass'} -> 'size=2in; material=Brass'"""
    return "; ".join(f"{k}={v}" for k, v in d.items())


# ================================================================ CATALOG
CATS = {"VLV": "Valves", "PIP": "Pipes", "FIT": "Fittings", "PMP": "Pumps",
        "BRG": "Bearings", "FST": "Fasteners", "SAF": "Safety", "CHM": "Chemicals"}

# (label, DN in mm, price factor relative to 2in)
SIZES = {"1/2in": (15, 0.35), "3/4in": (20, 0.5), "1in": (25, 0.7), "1-1/2in": (40, 0.9),
         "2in": (50, 1.0), "3in": (80, 1.8), "4in": (100, 2.6)}
PN = {"PN10": 0.9, "PN16": 1.0, "PN25": 1.2, "PN40": 1.5}

catalog = []  # list of dicts, one per product


def add(cat, num, name, price, specs):
    catalog.append({
        "sku": f"MS-{cat}-{num:04d}", "name": name, "category": CATS[cat],
        "unit_price": price, "stock": 0, "specs": spec_str(specs),
        "_cat": cat, "_hazmat": specs.get("hazmat") == "yes",   # _fields are internal, not written
    })


def unique_combos(make_one, n, taken=()):
    """Call make_one() until we have n distinct combos (skipping any in `taken`)."""
    seen, out = set(taken), []
    while len(out) < n:
        c = make_one()
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


# ---- Valves (30): the hero 2-inch brass ball valve + look-alikes + random valves
VALVE_TYPES = {"Ball Valve": 1.0, "Gate Valve": 1.2, "Globe Valve": 1.5, "Non-Return Valve": 1.1}
VALVE_MATS = {"Brass": 1.0, "Forged Brass": 1.15, "SS304": 1.8, "SS316": 2.3, "Cast Iron": 0.8}


def add_valve(num, vtype, size, mat, pn, thread):
    dn, size_f = SIZES[size]
    price = 1450 * VALVE_TYPES[vtype] * size_f * VALVE_MATS[mat] * PN[pn]
    price *= {"BSP": 1.0, "NPT": 1.05, "flanged": 1.3}[thread]
    end = "flanged" if thread == "flanged" else "threaded"
    name = f"{vtype} {size} {mat} {'Flanged' if end == 'flanged' else thread} {pn}"
    add("VLV", num, name, r5(price),
        {"type": vtype.lower(), "size": size, "dn": dn, "material": mat, "pressure": pn,
         "thread": "n/a" if end == "flanged" else thread, "end": end})


HERO_VALVES = [  # numbers 0200-0205, fixed on purpose
    ("Ball Valve", "2in", "Brass", "PN16", "BSP"),         # MS-VLV-0200  THE 2-inch brass valve
    ("Ball Valve", "2in", "Brass", "PN16", "NPT"),         # MS-VLV-0201  same, NPT thread
    ("Ball Valve", "2in", "Brass", "PN25", "BSP"),         # MS-VLV-0202  same, higher pressure
    ("Ball Valve", "1-1/2in", "Brass", "PN16", "BSP"),     # MS-VLV-0203  one size down
    ("Ball Valve", "2in", "Forged Brass", "PN16", "BSP"),  # MS-VLV-0204  forged brass
    ("Gate Valve", "2in", "Brass", "PN16", "BSP"),         # MS-VLV-0205  different valve type
]
for i, v in enumerate(HERO_VALVES):
    add_valve(200 + i, *v)


def random_valve():
    vtype = random.choice(list(VALVE_TYPES))
    size = random.choice(list(SIZES))
    mat = random.choice(list(VALVE_MATS))
    pn = random.choice(list(PN))
    if "Brass" in mat and pn == "PN40":
        pn = "PN25"                                   # brass valves don't go to PN40
    thread = "flanged" if size in ("3in", "4in") or mat == "Cast Iron" else random.choice(["BSP", "NPT"])
    return (vtype, size, mat, pn, thread)


for i, v in enumerate(unique_combos(random_valve, 24, taken=HERO_VALVES)):
    add_valve(100 + i, *v)

# ---- Pipes (25), 6 m lengths
PIPE_TYPES = {  # name: (material, price for 2in x 6m, pressure options, thread options)
    "GI Pipe": ("GI", 1900, ["PN16", "PN25"], ["BSP", "NPT"]),
    "MS ERW Pipe": ("Mild Steel", 1500, ["PN16", "PN25"], ["plain end"]),
    "SS304 Pipe": ("SS304", 5200, ["PN40"], ["BSP", "plain end"]),
    "CPVC Pipe": ("CPVC", 900, ["PN10", "PN16"], ["solvent weld"]),
}


def random_pipe():
    t = random.choice(list(PIPE_TYPES))
    _, _, pns, threads = PIPE_TYPES[t]
    return (t, random.choice(list(SIZES)), random.choice(pns), random.choice(threads))


for i, (t, size, pn, thread) in enumerate(unique_combos(random_pipe, 25)):
    mat, base, _, _ = PIPE_TYPES[t]
    dn, size_f = SIZES[size]
    add("PIP", 100 + i, f"{t} {size} {pn} {thread} 6m", r5(base * size_f * PN[pn]),
        {"size": size, "dn": dn, "material": mat, "pressure": pn, "thread": thread, "length": "6m"})

# ---- Fittings (35), up to 2in
FIT_TYPES = {"90deg Elbow": 1.0, "Equal Tee": 1.3, "Union": 1.8, "Socket": 0.7,
             "Hex Nipple": 0.6, "End Cap": 0.6, "Plug": 0.5}
FIT_MATS = {"Brass": 220, "Malleable Iron": 90, "SS304": 380, "CPVC": 45}   # price of a 1in piece
SMALL_SIZES = ["1/2in", "3/4in", "1in", "1-1/2in", "2in"]


def random_fitting():
    mat = random.choice(list(FIT_MATS))
    thread = "solvent weld" if mat == "CPVC" else random.choice(["BSP", "NPT"])
    pn = "PN16" if mat == "CPVC" else random.choice(["PN16", "PN25"])
    return (random.choice(list(FIT_TYPES)), random.choice(SMALL_SIZES), mat, pn, thread)


for i, (t, size, mat, pn, thread) in enumerate(unique_combos(random_fitting, 35)):
    dn, size_f = SIZES[size]
    price = FIT_MATS[mat] * FIT_TYPES[t] * (size_f / 0.7) * PN[pn]
    add("FIT", 100 + i, f"{mat} {t} {size} {thread} {pn}", r5(price),
        {"type": t.lower(), "size": size, "dn": dn, "material": mat, "pressure": pn, "thread": thread})

# ---- Pumps (20)
PUMP_TYPES = {"Monoblock Pump": 1.0, "Self-Priming Pump": 1.2,
              "Openwell Submersible Pump": 1.4, "Borewell Submersible Pump": 1.8}
PUMP_INLET = {0.5: "1in", 1: "1in", 1.5: "1-1/2in", 2: "1-1/2in", 3: "2in", 5: "2in", 7.5: "3in"}


def random_pump():
    return (random.choice(list(PUMP_TYPES)), random.choice(list(PUMP_INLET)),
            random.choice(["Cast Iron", "SS304"]))


for i, (t, hp, mat) in enumerate(unique_combos(random_pump, 20)):
    price = 4500 * PUMP_TYPES[t] * hp ** 0.8 * (1.6 if mat == "SS304" else 1.0)
    phase = "single" if hp <= 2 else "three"
    add("PMP", 100 + i, f"{t} {hp}HP {phase}-phase {mat}", r5(price),
        {"type": t.lower(), "power_hp": hp, "kw": round(hp * 0.746, 2), "phase": phase,
         "size": PUMP_INLET[hp], "material": mat, "head_m": int(18 + hp * 6), "thread": "BSP"})

# ---- Bearings (26): every designation in ZZ and 2RS
BEARINGS = {"6201": (12, 32, 10), "6202": (15, 35, 11), "6203": (17, 40, 12), "6204": (20, 47, 14),
            "6205": (25, 52, 15), "6206": (30, 62, 16), "6207": (35, 72, 17), "6208": (40, 80, 18),
            "6301": (12, 37, 12), "6302": (15, 42, 13), "6303": (17, 47, 14), "6304": (20, 52, 15),
            "6305": (25, 62, 17)}
num = 100
for code, (bore, od, width) in BEARINGS.items():
    for seal, seal_f in (("ZZ", 1.0), ("2RS", 1.1)):
        price = (60 + bore * 6) * (1.4 if code.startswith("63") else 1.0) * seal_f
        add("BRG", num, f"Deep Groove Ball Bearing {code}-{seal}", r5(price),
            {"designation": f"{code}-{seal}", "size": f"{bore}mm bore", "bore_mm": bore, "od_mm": od,
             "width_mm": width, "seal": seal, "material": "Chrome Steel"})
        num += 1

# ---- Fasteners (30), sold per pack of 100
FST_TYPES = {"Hex Bolt": (450, True), "Hex Nut": (150, False), "Plain Washer": (60, False),
             "Spring Washer": (80, False), "Stud Bolt": (600, True), "Anchor Fastener": (1800, True)}
FST_SIZES = {"M8": 1.0, "M10": 1.5, "M12": 2.2, "M16": 4.0, "M20": 6.5}
FST_MATS = {"MS Zinc Plated": 1.0, "HT Grade 8.8": 1.6, "SS304": 3.2}


def random_fastener():
    t = random.choice(list(FST_TYPES))
    length = random.choice([40, 50, 75, 100]) if FST_TYPES[t][1] else None
    return (t, random.choice(list(FST_SIZES)), length, random.choice(list(FST_MATS)))


for i, (t, size, length, mat) in enumerate(unique_combos(random_fastener, 30)):
    base = FST_TYPES[t][0]
    price = base * FST_SIZES[size] * FST_MATS[mat] * ((length / 50) if length else 1)
    name = f"{t} {size}" + (f"x{length}" if length else "") + f" {mat} (pack of 100)"
    specs = {"type": t.lower(), "size": size}
    if length:
        specs["length_mm"] = length
    specs.update({"material": mat, "thread": "metric coarse", "pack": 100})
    add("FST", 100 + i, name, r5(price), specs)

# ---- Safety (18), hand-written list
SAFETY = [("Safety Helmet Ratchet Type White", 260, {"size": "free", "material": "HDPE", "standard": "IS 2925"}),
          ("Safety Helmet Ratchet Type Yellow", 260, {"size": "free", "material": "HDPE", "standard": "IS 2925"}),
          ("Safety Helmet Ratchet Type Red", 260, {"size": "free", "material": "HDPE", "standard": "IS 2925"})]
SAFETY += [(f"Nitrile Coated Gloves Size {s}", 85, {"size": s, "material": "nitrile", "standard": "EN 388"})
           for s in ("M", "L", "XL")]
SAFETY += [(f"Safety Shoes Steel Toe Size {s}", 1450, {"size": s, "material": "leather/PU", "standard": "IS 15298"})
           for s in ("7", "8", "9", "10")]
SAFETY += [("Leather Welding Gloves 14in", 240, {"size": "free", "material": "split leather"}),
           ("Safety Goggles Anti-Fog", 150, {"size": "free", "material": "polycarbonate", "standard": "IS 5983"}),
           ("Ear Muff 27dB", 420, {"size": "free", "material": "ABS", "rating": "27dB"}),
           ("Reflective Safety Vest", 180, {"size": "free", "material": "polyester"}),
           ("Full Body Harness Double Lanyard", 2850, {"size": "free", "material": "polyester webbing", "standard": "IS 3521"}),
           ("Face Shield with Visor", 320, {"size": "free", "material": "polycarbonate"}),
           ("N95 Respirator Mask (pack of 20)", 900, {"size": "free", "material": "non-woven", "pack": 20}),
           ("Chemical Splash Apron PVC", 380, {"size": "free", "material": "PVC"})]
for i, (name, price, specs) in enumerate(SAFETY):
    add("SAF", 100 + i, name, price, specs)

# ---- Chemicals (16). hazmat=yes items must ship by surface (policies/hazardous-goods.md)
def chem(pack, hazmat=None):
    s = {"pack": pack, "hazmat": "yes" if hazmat else "no"}
    if hazmat:
        s["un_number"], s["hazard_class"] = hazmat
    return s


CHEMICALS = [("PTFE Thread Seal Tape 12mm x 10m", 35, chem("1 roll")),
             ("PTFE Thread Seal Tape 19mm x 15m", 70, chem("1 roll")),
             ("Anaerobic Pipe Thread Sealant 50ml", 420, chem("50ml")),
             ("Liquid Gasket Maker 100g", 260, chem("100g")),
             ("Industrial Degreaser 5L", 1150, chem("5L", ("UN1993", "3 flammable liquid"))),
             ("Acetone Technical Grade 5L", 980, chem("5L", ("UN1090", "3 flammable liquid"))),
             ("Spray Paint Aerosol Red Oxide 400ml", 190, chem("400ml", ("UN1950", "2.1 flammable gas"))),
             ("Rust Remover Phosphoric 1L", 340, chem("1L", ("UN1805", "8 corrosive"))),
             ("Hydrochloric Acid 30% 5L", 520, chem("5L", ("UN1789", "8 corrosive"))),
             ("Compressor Oil ISO VG 68 5L", 1600, chem("5L")),
             ("Soluble Cutting Oil 5L", 1250, chem("5L")),
             ("Lithium Grease EP2 1kg", 380, chem("1kg")),
             ("Epoxy Steel Putty 100g", 210, chem("100g")),
             ("NC Thinner 5L", 890, chem("5L", ("UN1263", "3 flammable liquid"))),
             ("Penetrating Oil Spray 400ml", 260, chem("400ml", ("UN1950", "2.1 flammable gas"))),
             ("Pipe Cleaning Flux Paste 250g", 180, chem("250g"))]
for i, (name, price, specs) in enumerate(CHEMICALS):
    add("CHM", 100 + i, name, price, specs)

# ---- Stock levels
for p in catalog:
    if random.random() < 0.08:
        p["stock"] = 0                                    # ~8% out of stock
    elif p["_cat"] == "PMP":
        p["stock"] = random.randint(2, 25)
    else:
        p["stock"] = random.randint(10, 400)
BY_SKU = {p["sku"]: p for p in catalog}
BY_SKU["MS-VLV-0200"]["stock"] = 140                      # the hero valve is in stock

# ================================================================ CUSTOMERS
# Zones and transit days must match policies/shipping.md
ZONE_DAYS = {"A": 2, "B": 4, "C": 5, "D": 7}
STATE_ZONE = {"Maharashtra": "A", "Gujarat": "B", "Karnataka": "B", "Tamil Nadu": "B", "Kerala": "B",
              "Telangana": "B", "Andhra Pradesh": "B", "Madhya Pradesh": "B", "Uttar Pradesh": "C",
              "Rajasthan": "C", "Punjab": "C", "Haryana": "C", "Uttarakhand": "C", "Odisha": "C",
              "West Bengal": "C", "Assam": "D"}
GST_STATE_CODE = {"Maharashtra": 27, "Gujarat": 24, "Karnataka": 29, "Tamil Nadu": 33, "Kerala": 32,
                  "Telangana": 36, "Andhra Pradesh": 37, "Madhya Pradesh": 23, "Uttar Pradesh": 9,
                  "Rajasthan": 8, "Punjab": 3, "Haryana": 6, "Uttarakhand": 5, "Odisha": 21,
                  "West Bengal": 19, "Assam": 18}

CUSTOMERS = [  # (name, city, state, preferred_carrier, order weight)
    ("Apex Industries", "Pune", "Maharashtra", None, 4),
    ("Shree Ganesh Engineering Works", "Rajkot", "Gujarat", "Blue Dart", 3),   # always wants Blue Dart
    ("Kaveri Fabricators", "Coimbatore", "Tamil Nadu", None, 2),
    ("Sahyadri Agro Equipments", "Nashik", "Maharashtra", None, 2),
    ("Ganga Process Systems", "Kanpur", "Uttar Pradesh", None, 1),
    ("Deccan Hydraulics", "Hyderabad", "Telangana", None, 2),
    ("Malabar Marine Services", "Kochi", "Kerala", None, 1),
    ("Thar Infra Projects", "Jodhpur", "Rajasthan", None, 1),
    ("Indus Valley Plumbing Co.", "Ludhiana", "Punjab", None, 2),
    ("Narmada Textiles Pvt Ltd", "Surat", "Gujarat", None, 1),
    ("Kalinga Steel Fabricators", "Bhubaneswar", "Odisha", None, 1),
    ("Brahmaputra Tea Machinery", "Guwahati", "Assam", None, 1),
    ("Vindhya Cement Works", "Satna", "Madhya Pradesh", None, 1),
    ("Coromandel Chemicals", "Chennai", "Tamil Nadu", None, 2),
    ("Hooghly Engineering Co.", "Howrah", "West Bengal", None, 1),
    ("Mysore Precision Tools", "Mysuru", "Karnataka", None, 2),
    ("Sunrise Dairy Equipment", "Anand", "Gujarat", None, 1),
    ("Peninsula Builders", "Mumbai", "Maharashtra", None, 2),
    ("Aravalli Auto Components", "Gurugram", "Haryana", None, 2),
    ("Konkan Cold Chain", "Ratnagiri", "Maharashtra", None, 1),
    ("Doon Valley Hospitality", "Dehradun", "Uttarakhand", None, 1),
    ("Godavari Irrigation Solutions", "Rajahmundry", "Andhra Pradesh", None, 1),
]
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def fake_gstin(state):
    """Looks like a GSTIN (state code + PAN-like + 1Z + check char). Synthetic: checksum is not valid."""
    pan = "".join(random.choices(LETTERS, k=5)) + f"{random.randint(0, 9999):04d}" + random.choice(LETTERS)
    return f"{GST_STATE_CODE[state]:02d}{pan}1Z{random.choice(LETTERS + '0123456789')}"


customers = []
for i, (name, city, state, pref, weight) in enumerate(CUSTOMERS, start=1):
    customers.append({"customer_id": f"CUST-{i:04d}", "name": name, "city": city, "state": state,
                      "gstin": fake_gstin(state), "preferred_carrier": pref, "_weight": weight})
customers.append({"customer_id": "CUST-9999", "name": "TEST ACCOUNT - Internal QA", "city": "Bhiwandi",
                  "state": "Maharashtra", "gstin": None, "preferred_carrier": None, "_weight": 0})
CUST = {c["customer_id"]: c for c in customers}

# Approvers for special discounts (QTE-3). Policies name ROLES only; this table maps role -> person (D-040).
STAFF = [
    ("STF-001", "Rohan Mehta", "Sales Executive", "rohan.mehta@meridiansupply.example"),
    ("STF-002", "Anjali Iyer", "Sales Manager", "anjali.iyer@meridiansupply.example"),
]
APEX, SHREE, TEST_CUST = "CUST-0001", "CUST-0002", "CUST-9999"
REAL_CUSTOMERS = [c for c in customers if c["customer_id"] != TEST_CUST]

# ================================================================ ORDERS
CARRIERS = ["Blue Dart", "Delhivery", "DTDC", "Gati", "Safexpress", "India Post Speed Post"]
HAZMAT_CARRIERS = ["Gati", "Safexpress"]   # surface only, see policies/hazardous-goods.md
HEAVY_CATS = ("PMP", "PIP")                # pumps and 6 m pipes are too heavy for India Post
HEAVY_OK_CARRIERS = ["Delhivery", "DTDC", "Gati", "Safexpress"]


def expected_price(sku, qty):
    """The CORRECT unit price for a line: catalog price, minus 12% if qty >= 50."""
    price = BY_SKU[sku]["unit_price"]
    return round(price * (1 - BULK_DISCOUNT), 2) if qty >= BULK_QTY else float(price)


def make_lines(cust_id, exclude=()):
    """1-5 random line items, all priced correctly."""
    pool = [p for p in catalog if p["sku"] not in exclude]
    if CUST[cust_id]["preferred_carrier"]:
        pool = [p for p in pool if not p["_hazmat"]]       # their courier can't take hazmat
    n = random.choices([1, 2, 3, 4, 5], weights=[30, 30, 20, 12, 8])[0]
    lines = []
    for p in random.sample(pool, n):
        if p["_cat"] == "PMP":
            qty = random.randint(1, 4)
        elif p["_cat"] in ("FIT", "FST", "VLV", "SAF") and random.random() < 0.12:
            qty = random.randint(BULK_QTY, 150)            # legit bulk lines (discount applies)
        else:
            qty = random.randint(1, 40)
        lines.append({"sku": p["sku"], "qty": qty, "unit_price": expected_price(p["sku"], qty)})
    return lines


# Order dates: random, then sorted so order numbers rise with date (like a real system)
span = (TODAY - START).days
dates = sorted(START + timedelta(days=random.randint(0, span - 1)) for _ in range(N_ORDERS))

# ---- Decide which order index gets which planted scenario
IDX_10422 = 10422 - FIRST_ORDER_NO
old_pool = [i for i, d in enumerate(dates) if d <= TODAY - timedelta(days=30) and i != IDX_10422]
recent_pool = [i for i, d in enumerate(dates) if TODAY - timedelta(days=18) <= d <= TODAY - timedelta(days=10)]
random.shuffle(old_pool)
random.shuffle(recent_pool)

plans = {IDX_10422: ("apex_late_delivered", 7)}            # MS-10422: Apex, delivered 7 days late
plans[old_pool.pop()] = ("apex_late_delivered", 9)
plans[old_pool.pop()] = ("apex_late_delivered", 6)
plans[recent_pool.pop()] = ("apex_late_in_transit", None)  # shipped, still not delivered, overdue
plans[recent_pool.pop()] = ("apex_late_processing", None)  # never dispatched, overdue
plans[old_pool.pop()] = ("apex_near_miss", 5)              # exactly 5 days: NOT "more than 5"
plans[old_pool.pop()] = ("apex_near_miss", 4)              # 4 days: also NOT "more than 5" (D-036)
plans[old_pool.pop()] = ("apex_test_late", 12)             # late, but a test order: exclude
plans[old_pool.pop()] = ("apex_cancelled", None)           # promised date passed, but cancelled
for d in (6, 8, 11, 14):
    plans[old_pool.pop()] = ("other_late", d)              # late, but not Apex
for _ in range(4):
    plans[old_pool.pop()] = ("test", None)                 # test orders on the QA account

orders, items = [], []
apex_true_late = []        # indices of the 5 Apex orders that should be found

for i, od in enumerate(dates):
    plan, delay = plans.get(i, ("normal", None))

    # who is the customer?
    if plan.startswith("apex"):
        cust_id = APEX
    elif plan == "test":
        cust_id = TEST_CUST
    elif plan == "other_late":
        cust_id = random.choice([c for c in REAL_CUSTOMERS if c["customer_id"] != APEX])["customer_id"]
    else:
        cust_id = random.choices([c["customer_id"] for c in REAL_CUSTOMERS],
                                 weights=[c["_weight"] for c in REAL_CUSTOMERS])[0]

    transit = ZONE_DAYS[STATE_ZONE[CUST[cust_id]["state"]]]
    promised = od + timedelta(days=1 + transit)            # 1 day to dispatch + zone transit

    # dates and status
    ship = delivery = None
    if plan in ("apex_late_delivered", "apex_near_miss", "apex_test_late", "other_late"):
        ship = od + timedelta(days=random.randint(0, 1))
        delivery = promised + timedelta(days=delay)        # exactly `delay` days late
        status = "delivered"
    elif plan == "apex_late_in_transit":
        ship = od + timedelta(days=1)
        status = "shipped"
    elif plan == "apex_late_processing":
        status = "processing"
    elif plan == "apex_cancelled":
        status = "cancelled"
    else:  # normal (and plain test orders): delay is at most 2 days, so never a false trap
        if random.random() < 0.04:
            status = "cancelled"
        else:
            ship = od + timedelta(days=random.randint(0, 2))
            delivery = max(ship + timedelta(days=1), ship + timedelta(days=transit + random.randint(-1, 1)))
            if delivery <= TODAY:
                status = "returned" if random.random() < 0.03 else "delivered"
            elif ship <= TODAY:
                status, delivery = "shipped", None
            else:
                status, ship, delivery = "processing", None, None

    # line items (planted Apex orders use SKUs no other planted Apex order uses)
    exclude = {it["sku"] for idx in apex_true_late for it in orders[idx]["_lines"]} if plan.startswith("apex") else ()
    lines = make_lines(cust_id, exclude)
    if plan in ("apex_late_delivered", "apex_late_in_transit", "apex_late_processing"):
        apex_true_late.append(i)

    # carrier: customer's favourite, else hazmat-safe, else random. None until dispatched.
    if ship is None:
        carrier = None
    elif CUST[cust_id]["preferred_carrier"]:
        carrier = CUST[cust_id]["preferred_carrier"]
    elif any(BY_SKU[l["sku"]]["_hazmat"] for l in lines):
        carrier = random.choice(HAZMAT_CARRIERS)
    else:
        carrier = random.choice(CARRIERS)
        if carrier == "India Post Speed Post" and any(BY_SKU[l["sku"]]["_cat"] in HEAVY_CATS for l in lines):
            # SHP-3: India Post takes parcels up to 35 kg only. Swap WITHOUT drawing another random
            # number, so the random sequence (and every later order) stays exactly the same (D-043).
            carrier = HEAVY_OK_CARRIERS[i % len(HEAVY_OK_CARRIERS)]

    is_test = plan in ("test", "apex_test_late")
    notes = ""
    if plan == "test":
        notes = "QA test order - do not ship"
    elif plan == "apex_test_late":
        notes = "QA: testing delay alerts on Apex account - ignore"

    orders.append({"order_id": f"MS-{FIRST_ORDER_NO + i}", "customer_id": cust_id, "status": status,
                   "order_date": od, "ship_date": ship, "promised_date": promised,
                   "delivery_date": delivery, "carrier": carrier, "is_test": int(is_test),
                   "notes": notes, "_lines": lines, "_plan": plan})

# ---- Stock for the Apex "is it back in stock?" task (Challenge 6)
#   MS-10422: first item still out of stock, rest in stock (mixed)
#   the in-transit one: everything out of stock
#   the other three: everything back in stock
for idx in apex_true_late:
    o = orders[idx]
    for n, line in enumerate(o["_lines"]):
        p = BY_SKU[line["sku"]]
        out = (o["_plan"] == "apex_late_in_transit") or (idx == IDX_10422 and n == 0)
        p["stock"] = 0 if out else max(p["stock"], line["qty"] + random.randint(5, 50))

# ---- "Same as last time": Shree Ganesh's latest delivered order contains the hero valve
shree_last = max((o for o in orders if o["customer_id"] == SHREE and o["status"] == "delivered"),
                 key=lambda o: o["order_date"])
shree_last["_lines"][0] = {"sku": "MS-VLV-0200", "qty": 20, "unit_price": expected_price("MS-VLV-0200", 20)}
shree_last["_plan"] = "shree_last"

# ---- EXACTLY 10 planted pricing mismatches
candidates = [o for o in orders if o["_plan"] == "normal" and o["status"] != "cancelled"
              and BY_SKU[o["_lines"][0]["sku"]]["_cat"] != "PMP"]
mismatch_orders = random.sample(candidates, 10)
MISMATCH_TYPES = ["overcharged +10%", "overcharged +8%", "overcharged +15%", "undercharged -20%",
                  "bulk discount given below 50 units", "bulk discount given below 50 units",
                  "bulk discount missing at 50+ units", "bulk discount missing at 50+ units",
                  "decimal slip (price / 10)", "charged another SKU's price"]
planted_mismatches = []
for o, kind in zip(mismatch_orders, MISMATCH_TYPES):
    line = o["_lines"][0]
    sku = line["sku"]
    if kind.startswith("bulk discount given"):
        line["qty"] = random.randint(30, 45)
        line["unit_price"] = round(BY_SKU[sku]["unit_price"] * (1 - BULK_DISCOUNT), 2)
    elif kind.startswith("bulk discount missing"):
        line["qty"] = random.randint(60, 120)
        line["unit_price"] = float(BY_SKU[sku]["unit_price"])
    elif kind == "charged another SKU's price":
        same_cat = [p for p in catalog if p["_cat"] == BY_SKU[sku]["_cat"]
                    and abs(p["unit_price"] - BY_SKU[sku]["unit_price"]) > 0.05 * BY_SKU[sku]["unit_price"]]
        line["unit_price"] = expected_price(random.choice(same_cat)["sku"], line["qty"])
    else:
        factor = {"overcharged +10%": 1.10, "overcharged +8%": 1.08, "overcharged +15%": 1.15,
                  "undercharged -20%": 0.80, "decimal slip (price / 10)": 0.10}[kind]
        line["unit_price"] = round(expected_price(sku, line["qty"]) * factor, 2)
    assert abs(line["unit_price"] - expected_price(sku, line["qty"])) > 0.01, "mismatch must be real"
    planted_mismatches.append((o["order_id"], 1, sku, line["qty"], line["unit_price"],
                               expected_price(sku, line["qty"]), kind))

# ---- Totals (computed from the lines actually charged, so totals agree with lines)
for o in orders:
    subtotal = sum(l["qty"] * l["unit_price"] for l in o["_lines"])
    o["total_incl_gst"] = round(subtotal * (1 + GST_RATE), 2)

# ================================================================ WRITE FILES
with open(CATALOG_CSV, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=["sku", "name", "category", "unit_price", "stock", "specs"],
                       extrasaction="ignore")              # skip the internal _fields
    w.writeheader()
    w.writerows(sorted(catalog, key=lambda p: p["sku"]))

ORDERS_DB.unlink(missing_ok=True)                          # start from a clean file every run
con = sqlite3.connect(ORDERS_DB)
con.executescript("""
CREATE TABLE customers (
    customer_id       TEXT PRIMARY KEY,      -- CUST-0001
    name              TEXT NOT NULL,
    gstin             TEXT,                  -- NULL for the internal test account
    city              TEXT,
    state             TEXT,
    preferred_carrier TEXT                   -- NULL = no preference
);
CREATE TABLE orders (
    order_id       TEXT PRIMARY KEY,         -- MS-10422
    customer_id    TEXT NOT NULL REFERENCES customers(customer_id),
    status         TEXT NOT NULL,            -- processing | shipped | delivered | returned | cancelled
    order_date     TEXT NOT NULL,            -- ISO dates: YYYY-MM-DD
    ship_date      TEXT,
    promised_date  TEXT NOT NULL,
    delivery_date  TEXT,
    carrier        TEXT,                     -- NULL until dispatched
    total_incl_gst REAL NOT NULL,            -- INR, sum(qty * unit_price) * 1.18
    is_test        INTEGER NOT NULL DEFAULT 0,
    notes          TEXT
);
CREATE TABLE order_items (
    order_id   TEXT NOT NULL REFERENCES orders(order_id),
    line_no    INTEGER NOT NULL,
    sku        TEXT NOT NULL,                -- matches catalog.csv (a CSV, so no SQL foreign key)
    qty        INTEGER NOT NULL,
    unit_price REAL NOT NULL,                -- INR actually charged, before GST
    PRIMARY KEY (order_id, line_no)
);
CREATE TABLE staff (
    staff_id TEXT PRIMARY KEY,               -- STF-001
    name     TEXT NOT NULL,
    role     TEXT NOT NULL,                  -- must match the role names used in the policies
    email    TEXT NOT NULL
);
""")
con.executemany("INSERT INTO staff VALUES (?,?,?,?)", STAFF)
con.executemany("INSERT INTO customers VALUES (:customer_id, :name, :gstin, :city, :state, :preferred_carrier)",
                customers)
iso = lambda d: d.isoformat() if d else None
con.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [(o["order_id"], o["customer_id"], o["status"], iso(o["order_date"]), iso(o["ship_date"]),
                  iso(o["promised_date"]), iso(o["delivery_date"]), o["carrier"], o["total_incl_gst"],
                  o["is_test"], o["notes"]) for o in orders])
con.executemany("INSERT INTO order_items VALUES (?,?,?,?,?)",
                [(o["order_id"], n, l["sku"], l["qty"], l["unit_price"])
                 for o in orders for n, l in enumerate(o["_lines"], start=1)])
con.commit()

# ================================================================ VERIFY (re-read the files, independently)
print(f"catalog.csv : {len(catalog)} products")
print(f"orders.db   : {con.execute('SELECT COUNT(*) FROM customers').fetchone()[0]} customers, "
      f"{con.execute('SELECT COUNT(*) FROM orders').fetchone()[0]} orders, "
      f"{con.execute('SELECT COUNT(*) FROM order_items').fetchone()[0]} line items")

# 1) Pricing mismatches: compare every line to catalog price (+ bulk rule)
with open(CATALOG_CSV, encoding="utf-8") as f:
    cat_price = {r["sku"]: float(r["unit_price"]) for r in csv.DictReader(f)}
found = []
for oid, ln, sku, qty, price in con.execute("SELECT order_id, line_no, sku, qty, unit_price FROM order_items"):
    exp = round(cat_price[sku] * (1 - BULK_DISCOUNT), 2) if qty >= BULK_QTY else cat_price[sku]
    if abs(price - exp) > 0.01:
        found.append((oid, ln, sku, qty, price, exp))
print(f"\nPRICING MISMATCHES found by re-check: {len(found)} (must be 10)")
kinds = {m[0]: m[6] for m in planted_mismatches}
for oid, ln, sku, qty, price, exp in sorted(found):
    print(f"  {oid} line {ln}  {sku:<12} qty {qty:>3}  charged {price:>9.2f}  catalog {exp:>9.2f}  [{kinds[oid]}]")
assert len(found) == 10

# 2) Delays, computed in SQL the way a tool would do it
DELAY_SQL = f"""
SELECT o.order_id, c.name, o.status, o.promised_date, o.delivery_date, o.is_test,
       CAST(julianday(COALESCE(o.delivery_date, '{TODAY}')) - julianday(o.promised_date) AS INT) AS days_late
FROM orders o JOIN customers c USING (customer_id)
WHERE o.status != 'cancelled' AND days_late > 0 AND (c.name LIKE 'Apex%' OR days_late > 5)
ORDER BY c.name, o.order_id
"""
print(f"\nLATE ORDERS (as of {TODAY}): all Apex lateness + anyone > 5 days")
for oid, name, status, prom, deliv, test, late in con.execute(DELAY_SQL):
    tag = "TEST ORDER" if test else ("<-- Apex >5 days" if name.startswith("Apex") and late > 5 else "")
    print(f"  {oid}  {name:<30} {status:<10} promised {prom}  delivered {deliv or '-':<10}  {late:>2}d late  {tag}")

print("\nAPEX >5-DAY ORDERS: their items and current stock")
for idx in apex_true_late:
    o = orders[idx]
    stock = ", ".join(f"{l['sku']} stock={BY_SKU[l['sku']]['stock']}" for l in o["_lines"])
    print(f"  {o['order_id']}: {stock}")

print("\nAPEX CANCELLED (promised date passed, but cancelled: not 'delayed'):")
for o in orders:
    if o["_plan"] == "apex_cancelled":
        print(f"  {o['order_id']} promised {o['promised_date']} status {o['status']}")

# 3) Carrier rules: no India Post for pumps or pipes (SHP-3); no hazmat on non-hazmat carriers (HAZ-2)
heavy_by_post = con.execute("""
    SELECT DISTINCT o.order_id FROM orders o JOIN order_items i USING (order_id)
    WHERE o.carrier = 'India Post Speed Post' AND (i.sku LIKE 'MS-PMP-%' OR i.sku LIKE 'MS-PIP-%')
""").fetchall()
assert not heavy_by_post, f"India Post carrying pumps/pipes: {heavy_by_post}"
hazmat_skus = [p["sku"] for p in catalog if p["_hazmat"]]
bad_hazmat = con.execute(f"""
    SELECT DISTINCT o.order_id FROM orders o JOIN order_items i USING (order_id)
    WHERE i.sku IN ({','.join('?' * len(hazmat_skus))}) AND o.carrier NOT IN ('Gati', 'Safexpress')
""", hazmat_skus).fetchall()
assert not bad_hazmat, f"hazmat on a non-hazmat carrier: {bad_hazmat}"
print("\nCARRIER RULES: OK (no India Post with pumps/pipes; hazmat only by Gati/Safexpress)")

print("\nTEST ORDERS:")
for oid, cust, notes in con.execute("SELECT order_id, customer_id, notes FROM orders WHERE is_test = 1"):
    print(f"  {oid}  {cust}  {notes}")

print(f"\nSHREE GANESH last delivered order (for 'same as last time'): {shree_last['order_id']} "
      f"on {shree_last['order_date']}: " + ", ".join(f"{l['sku']} x{l['qty']}" for l in shree_last["_lines"]))
print("HERO VALVE + look-alikes:")
for n in range(200, 206):
    p = BY_SKU[f"MS-VLV-{n:04d}"]
    print(f"  {p['sku']}  ₹{p['unit_price']:<6} {p['name']}")
con.close()
