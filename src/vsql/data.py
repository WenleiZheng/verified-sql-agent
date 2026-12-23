"""Deterministic, fictional online-bookstore data with the traps real tables have.

Traps on purpose: guest orders (NULL customer_id), test accounts, cancelled orders, several shipments
and refunds per order, NULL countries, and orders placed late on the last day of a month.
"""

import random
from datetime import datetime, timedelta
from pathlib import Path

import duckdb

SCHEMA = """
CREATE TABLE customers (customer_id INTEGER, email VARCHAR, country VARCHAR, signed_up_at TIMESTAMP, is_test BOOLEAN);
CREATE TABLE books (book_id INTEGER, title VARCHAR, category VARCHAR, price_cents INTEGER);
CREATE TABLE orders (order_id INTEGER, customer_id INTEGER, ordered_at TIMESTAMP, status VARCHAR);
CREATE TABLE order_items (order_id INTEGER, book_id INTEGER, quantity INTEGER, unit_price_cents INTEGER);
CREATE TABLE shipments (shipment_id INTEGER, order_id INTEGER, shipped_at TIMESTAMP);
CREATE TABLE refunds (refund_id INTEGER, order_id INTEGER, refunded_at TIMESTAMP, amount_cents INTEGER);
"""

# Told to the model, so that it is not asked to guess what the data means.
DATA_NOTES = """
- Amounts are integer cents. orders.status is 'paid' or 'cancelled'.
- orders.customer_id is NULL for guest checkouts. Guest orders are real sales.
- customers.is_test marks internal test accounts.
- customers.country can be NULL.
- One order can have several items, shipments and refunds.
"""

_COUNTRIES = ["FR", "DE", "IT", "ES", None]
_CATEGORIES = ["fiction", "science", "history", "travel"]


def build(path: Path, seed: int = 7) -> Path:
    """Create the database file at `path`, replacing any existing one."""
    rng = random.Random(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)

    start = datetime(2025, 12, 1)
    span_seconds = int((datetime(2026, 5, 1) - start).total_seconds())

    def moment() -> datetime:
        return start + timedelta(seconds=rng.randrange(span_seconds))

    customers = [
        (i, f"reader{i}@example.com", rng.choice(_COUNTRIES), datetime(2025, 6, 1) + timedelta(days=rng.randrange(180)), i % 37 == 0)
        for i in range(1, 401)
    ]
    books = [(i, f"Book {i:02d}", rng.choice(_CATEGORIES), rng.randrange(800, 4000, 50)) for i in range(1, 41)]

    orders, items, shipments, refunds = [], [], [], []
    for order_id in range(1, 3001):
        customer_id = None if rng.random() < 0.08 else rng.randrange(1, 361)  # 361-400 get no order here
        ordered_at = moment()
        if order_id % 100 == 0:  # late on the last day of a month
            last_day = rng.choice([datetime(2026, 1, 31), datetime(2026, 2, 28), datetime(2026, 3, 31)])
            ordered_at = last_day.replace(hour=23, minute=rng.randrange(60))
        status = "cancelled" if rng.random() < 0.07 else "paid"
        orders.append((order_id, customer_id, ordered_at, status))

        total = 0
        for book_id in rng.sample(range(1, 41), rng.choice([1, 1, 2, 3])):
            quantity, price = rng.choice([1, 1, 1, 2]), books[book_id - 1][3]
            items.append((order_id, book_id, quantity, price))
            total += quantity * price
        for _ in range(rng.choice([1, 1, 1, 2]) if status == "paid" else 0):
            shipments.append((len(shipments) + 1, order_id, ordered_at + timedelta(days=rng.randrange(1, 8))))
        if status == "paid" and rng.random() < 0.06:
            parts = rng.choice([1, 2])
            for _ in range(parts):
                refunds.append((len(refunds) + 1, order_id, ordered_at + timedelta(days=rng.randrange(2, 20)), total // (parts * 2)))

    # Five customers whose only order was cancelled: they did place an order.
    for offset in range(5):
        order_id = 3001 + offset
        orders.append((order_id, 361 + offset, datetime(2026, 2, 10 + offset, 12), "cancelled"))
        items.append((order_id, 1, 1, books[0][3]))

    con = duckdb.connect(str(path))
    con.execute(SCHEMA)
    for table, rows in [
        ("customers", customers),
        ("books", books),
        ("orders", orders),
        ("order_items", items),
        ("shipments", shipments),
        ("refunds", refunds),
    ]:
        marks = ",".join("?" * len(rows[0]))
        con.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
    con.close()
    return path
