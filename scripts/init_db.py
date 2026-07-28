"""
Create tables and seed a small accounts table + SKU reference list.
Per the brief: "A small accounts table you resolve against, plus a short
product/SKU reference list to match observed products, is plenty."
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import init_db, SessionLocal
from app.models import Account, SkuReference

ACCOUNTS = [
    "Corner Market #12",
    "Riverside Grocers",
    "Downtown Express Mart",
]

SKUS = [
    ("Coca-Cola", "Classic", "12oz can"),
    ("Coca-Cola", "Classic", "20oz bottle"),
    ("Pepsi", "Cola", "12oz can"),
    ("Sprite", "Lemon-Lime", "20oz bottle"),
    ("Lay's", "Classic", "family size"),
    ("Doritos", "Nacho Cheese", "family size"),
    ("Doritos", "Cool Ranch", "single serve"),
    ("Red Bull", "Original", "8.4oz can"),
]


def main():
    init_db()
    db = SessionLocal()
    try:
        for name in ACCOUNTS:
            if not db.query(Account).filter_by(name=name).first():
                db.add(Account(name=name))
        for brand, product, size in SKUS:
            exists = db.query(SkuReference).filter_by(
                brand=brand, product=product, size_or_pack=size
            ).first()
            if not exists:
                db.add(SkuReference(brand=brand, product=product, size_or_pack=size))
        db.commit()
        print(f"Seeded {len(ACCOUNTS)} accounts and {len(SKUS)} SKU reference rows.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
