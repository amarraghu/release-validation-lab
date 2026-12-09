"""Generate the "captured production workload" used for replay testing in CD.

At Snowflake scale this would be a sample of real customer queries, replayed
against the new release with results compared by fingerprint (the raw data is
never shown to engineers). Here we generate three fictional customers with
their own tables and query habits.

    python -m rvl workload    # rewrites data/prod_workload.json
"""

import json
import random

from rvl.paths import ROOT, WORKLOAD

SEED = 11


def _fmt(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, str):
        return "'" + v.replace("'", "''") + "'"
    return repr(v)


def _inserts(table, rows, chunk=40):
    out = []
    for i in range(0, len(rows), chunk):
        values = ", ".join("(" + ", ".join(_fmt(v) for v in r) + ")" for r in rows[i:i + chunk])
        out.append(f"INSERT INTO {table} VALUES {values}")
    return out


def build(seed: int = SEED) -> dict:
    rng = random.Random(seed)
    customers = []

    # acme: retail sales, amounts grow over time (so range filters prune well)
    rows = []
    for i in range(1, 161):
        region = rng.choice(["us", "eu", "apac", "latam", None])
        amount = None if rng.random() < 0.05 else round(i * 2.5 + rng.uniform(-5, 5), 2)
        qty = None if rng.random() < 0.05 else rng.randint(1, 9)
        discount = rng.choice([None, 0.0, 0.05, 0.1, 0.15])
        rows.append((i, region, amount, qty, discount))
    customers.append({
        "name": "acme",
        "setup": ["CREATE TABLE acme_sales (id INT, region TEXT, amount FLOAT, qty INT, discount FLOAT)"]
                 + _inserts("acme_sales", rows),
        "queries": [
            "SELECT COUNT(*), SUM(amount) FROM acme_sales WHERE amount >= 300.0",
            "SELECT id, amount FROM acme_sales WHERE amount > 150.5 AND amount <= 200.0 ORDER BY id",
            "SELECT region, COUNT(*), AVG(qty) FROM acme_sales GROUP BY region ORDER BY region",
            "SELECT region, SUM(amount) AS revenue FROM acme_sales WHERE amount IS NOT NULL GROUP BY region ORDER BY revenue DESC",
            "SELECT AVG(qty), MIN(qty), MAX(qty) FROM acme_sales WHERE region = 'eu'",
            "SELECT COUNT(amount), COUNT(region), COUNT(*) FROM acme_sales",
            "SELECT id FROM acme_sales WHERE NOT (discount > 0.05) ORDER BY id LIMIT 20",
            "SELECT id, amount FROM acme_sales ORDER BY amount DESC LIMIT 5",
            "SELECT id FROM acme_sales WHERE id <= 41 AND region IS NULL ORDER BY id",
            "SELECT COUNT(*), MAX(id) FROM acme_sales WHERE id <= 41",
            "SELECT COUNT(*) FROM acme_sales WHERE region = 'us' OR amount < 20.0",
            "SELECT SUM(amount) FROM acme_sales WHERE id > 1000",
            "select region, count(*) from acme_sales where qty >= 5 group by region order by 2 desc, 1",
            "SELECT ROUND(AVG(amount), 1) FROM acme_sales WHERE region = 'apac'",
            "SELECT COALESCE(region, 'unknown') AS r, COUNT(*) FROM acme_sales GROUP BY COALESCE(region, 'unknown') ORDER BY r",
        ],
    })

    # globex: application events, latency analysis
    rows = []
    for i in range(1, 201):
        kind = rng.choice(["login", "query", "query", "export", "error's"])
        latency = None if rng.random() < 0.04 else round(rng.lognormvariate(3, 0.6), 3)
        rows.append((i, rng.randint(1, 25), kind, latency, rng.random() > 0.1))
    customers.append({
        "name": "globex",
        "setup": ["CREATE TABLE globex_events (ts INT, user_id INT, kind TEXT, latency_ms FLOAT, ok BOOL)"]
                 + _inserts("globex_events", rows),
        "queries": [
            "SELECT kind, COUNT(*), AVG(latency_ms) FROM globex_events GROUP BY kind ORDER BY kind",
            "SELECT COUNT(*) FROM globex_events WHERE latency_ms > 40.0",
            "SELECT user_id, COUNT(*) AS n FROM globex_events WHERE ok = FALSE GROUP BY user_id ORDER BY n DESC, user_id LIMIT 5",
            "SELECT ts FROM globex_events WHERE kind = 'error''s' AND ts >= 150 ORDER BY ts",
            "SELECT AVG(user_id) FROM globex_events WHERE kind = 'login'",
            "SELECT COUNT(latency_ms) FROM globex_events WHERE ts < 100",
            "SELECT ts, latency_ms FROM globex_events WHERE ts >= 190 ORDER BY latency_ms DESC",
            "SELECT kind, MAX(latency_ms) FROM globex_events WHERE ok = TRUE OR latency_ms < 5.0 AND ts > 100 GROUP BY kind ORDER BY kind",
            "select count(*) from globex_events where latency_ms is null",
            "SELECT ROUND(latency_ms, 0), LENGTH(kind) FROM globex_events WHERE ts <= 6 ORDER BY 1",
            "SELECT ts FROM globex_events WHERE ts > 190 OR ts < 3 ORDER BY ts DESC",
        ],
    })

    # initech: inventory with sparse prices
    rows = []
    for i in range(1, 121):
        price = None if rng.random() < 0.08 else round(rng.uniform(1, 500), 2)
        rows.append((f"sku-{i:04d}", rng.choice(["north", "south", "east", None]), rng.randint(0, 60), price))
    customers.append({
        "name": "initech",
        "setup": ["CREATE TABLE initech_inventory (sku TEXT, warehouse TEXT, units INT, price FLOAT)"]
                 + _inserts("initech_inventory", rows),
        "queries": [
            "SELECT warehouse, SUM(units), AVG(units) FROM initech_inventory GROUP BY warehouse ORDER BY warehouse",
            "SELECT sku FROM initech_inventory WHERE price >= 499.5 ORDER BY sku",
            "SELECT COUNT(*) FROM initech_inventory WHERE units = 0",
            "SELECT sku, units FROM initech_inventory WHERE sku >= 'sku-0110' ORDER BY sku",
            "SELECT AVG(units) FROM initech_inventory WHERE warehouse IS NULL",
            "SELECT warehouse, COUNT(price) FROM initech_inventory GROUP BY warehouse ORDER BY 1",
            "SELECT sku FROM initech_inventory WHERE NOT (price < 250.0) AND units > 50 ORDER BY sku",
            "SELECT MIN(price), MAX(price) FROM initech_inventory WHERE price > 100.25 AND price < 120.75",
            "SELECT UPPER(COALESCE(warehouse, 'none')), COUNT(*) FROM initech_inventory GROUP BY UPPER(COALESCE(warehouse, 'none')) ORDER BY 1",
        ],
    })
    for c in customers:
        c["queries"] = [{"id": f"{c['name']}-q{i + 1:02d}", "sql": q} for i, q in enumerate(c["queries"])]
    return {
        "captured": "2026-11-30",
        "note": "Synthetic stand-in for a sampled production workload. Replay compares result fingerprints, "
                "never raw rows.",
        "customers": customers,
    }


def main(args) -> None:
    data = build()
    WORKLOAD.write_text(json.dumps(data, indent=1))
    n = sum(len(c["queries"]) for c in data["customers"])
    print(f"Wrote {WORKLOAD.relative_to(ROOT)}: {len(data['customers'])} customers, {n} queries")
