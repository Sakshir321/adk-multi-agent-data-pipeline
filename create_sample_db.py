"""
Sample e-commerce database banata hai (sab data nakli / synthetic hai).
Chalane ke liye:  python create_sample_db.py
Output: ecommerce.db (SQLite, 3 tables) aur har table ki ek CSV file.

Tables:
  customers -> customer ki jaankari
  products  -> products, category aur price
  orders    -> kis customer ne kya, kab aur kitna khareeda

Cleaning practice ke liye data me jaan-boojhkar gadbadiyaan daali gayi hain.
"""
import random
import sqlite3
from datetime import date, timedelta

import pandas as pd

random.seed(7)

# ---------------- customers ----------------
FIRST = ["Aarav", "Diya", "Rohan", "Sneha", "Kabir", "Ananya", "Ishaan", "Meera",
         "Vivaan", "Riya", "Aditya", "Neha", "Karan", "Pooja", "Arjun", "Simran"]
LAST = ["Sharma", "Verma", "Patel", "Reddy", "Singh", "Iyer", "Gupta", "Khan", "Das", "Joshi"]
CITIES = ["Mumbai", "Delhi", "Bengaluru", "Hyderabad", "Pune", "Kolkata", "Jaipur", "Lucknow"]

customers = []
for i in range(1, 201):
    f, l = random.choice(FIRST), random.choice(LAST)
    customers.append({
        "customer_id": i,
        "name": f"{f} {l}",
        "email": f"{f.lower()}.{l.lower()}{i}@example.com",
        "city": random.choice(CITIES),
        "signup_date": (date(2025, 1, 1) + timedelta(days=random.randint(0, 540))).isoformat(),
    })
customers = pd.DataFrame(customers)

# ---------------- products ----------------
CATALOG = {
    "Electronics": [("Wireless Earbuds", 1999), ("Smartwatch", 3499), ("Power Bank 10000mAh", 1199),
                    ("Bluetooth Speaker", 2499), ("USB-C Charger", 799)],
    "Fashion": [("Cotton Kurta", 899), ("Denim Jeans", 1499), ("Running Shoes", 2799),
                ("Silk Saree", 3999), ("Sunglasses", 699)],
    "Home & Kitchen": [("Pressure Cooker", 1899), ("Non-stick Tawa", 749), ("Mixer Grinder", 3299),
                       ("Bedsheet Set", 1099), ("Water Bottle", 349)],
    "Books": [("Python Basics", 499), ("Data Science Handbook", 899), ("Hindi Novel", 299),
              ("Kids Story Book", 199)],
    "Beauty": [("Face Wash", 249), ("Hair Oil", 199), ("Sunscreen SPF50", 449), ("Perfume", 1299)],
}
products, pid = [], 1
for cat, items in CATALOG.items():
    for name, price in items:
        products.append({"product_id": pid, "product_name": name, "category": cat, "price": price})
        pid += 1
products = pd.DataFrame(products)

# ---------------- orders ----------------
STATUSES = ["Delivered", "Shipped", "Cancelled", "Returned", "Pending"]
PAYMENTS = ["UPI", "Credit Card", "Debit Card", "Cash on Delivery", "Net Banking"]

orders = []
for i in range(1, 1001):
    p = products.sample(1, random_state=random.randint(0, 10**6)).iloc[0]
    qty = random.choices([1, 2, 3, 4], weights=[70, 20, 7, 3])[0]
    discount = random.choice([0, 0, 0, 5, 10, 15, 20])
    orders.append({
        "order_id": 50000 + i,
        "customer_id": random.randint(1, 200),
        "product_id": int(p.product_id),
        "order_date": (date(2026, 1, 1) + timedelta(days=random.randint(0, 330))).isoformat(),
        "quantity": qty,
        "discount_pct": discount,
        "amount": round(p.price * qty * (1 - discount / 100), 2),
        "payment_method": random.choice(PAYMENTS),
        "status": random.choices(STATUSES, weights=[60, 12, 10, 8, 10])[0],
    })
orders = pd.DataFrame(orders)

# ---------------- jaan-boojhkar gadbadiyaan ----------------
idx = customers.sample(20, random_state=1).index
customers.loc[idx[:8], "city"] = customers.loc[idx[:8], "city"].str.lower()          # "mumbai"
customers.loc[idx[8:12], "city"] = "  " + customers.loc[idx[8:12], "city"]           # extra space
customers.loc[idx[12:16], "email"] = None                                            # khaali email
customers.loc[idx[16:20], "city"] = customers.loc[idx[16:20], "city"].replace(
    {"Bengaluru": "Bangalore", "Mumbai": "Bombay"})                                   # purane naam

idx = orders.sample(40, random_state=2).index
orders.loc[idx[:10], "payment_method"] = "upi"                                         # chhote akshar
orders.loc[idx[10:18], "amount"] = None                                                # khaali amount
orders.loc[idx[18:22], "quantity"] = -1                                                # galat quantity
orders.loc[idx[22:28], "status"] = orders.loc[idx[22:28], "status"].str.upper()        # "DELIVERED"
orders = pd.concat([orders, orders.sample(15, random_state=3)], ignore_index=True)     # 15 duplicates

# ---------------- save ----------------
with sqlite3.connect("ecommerce.db") as con:
    customers.to_sql("customers", con, if_exists="replace", index=False)
    products.to_sql("products", con, if_exists="replace", index=False)
    orders.to_sql("orders", con, if_exists="replace", index=False)

customers.to_csv("customers.csv", index=False)
products.to_csv("products.csv", index=False)
orders.to_csv("orders.csv", index=False)

print(f"Ban gaya! customers={len(customers)}, products={len(products)}, orders={len(orders)}")
