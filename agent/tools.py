from langchain_core.tools import tool
from bson import ObjectId
from datetime import datetime
from typing import Optional

import contextvars
current_seller_id: contextvars.ContextVar[str] = contextvars.ContextVar("current_seller_id")
pending_navigation: contextvars.ContextVar[str] = contextvars.ContextVar("pending_navigation", default="")
pending_data_changed: contextvars.ContextVar[bool] = contextvars.ContextVar("pending_data_changed", default=False)

# Fallback store — context vars may not propagate back from LangGraph tool tasks
_nav_fallback: dict[str, str] = {}
_data_fallback: dict[str, bool] = {}


def set_navigation(route: str):
    """Set navigation route via context var + fallback store."""
    pending_navigation.set(route)
    try:
        _nav_fallback[current_seller_id.get()] = route
    except LookupError:
        pass


def set_data_changed():
    """Mark data as changed via context var + fallback store."""
    pending_data_changed.set(True)
    try:
        _data_fallback[current_seller_id.get()] = True
    except LookupError:
        pass


def pop_signals(seller_id: str) -> tuple[str, bool]:
    """Read and clear navigation + data_changed signals (context var OR fallback)."""
    nav = pending_navigation.get() or _nav_fallback.pop(seller_id, "")
    data = pending_data_changed.get() or _data_fallback.pop(seller_id, False)
    return nav, data


def get_db():
    from database import db
    return db


# ── Tools ─────────────────────────────────────────────────────────────────────

@tool
async def add_product(product_name: str, price: float, quantity: int = 1, description: str = "", category: str = "") -> str:
    """Open the add-product form and pre-fill the given fields. The seller will review, complete remaining fields, and submit manually."""
    from urllib.parse import urlencode
    params = {k: v for k, v in {
        "name": product_name,
        "price": int(price) if price == int(price) else price,
        "quantity": quantity,
        "description": description,
        "category": category,
    }.items() if v}
    set_navigation(f"/dashboard/products/add?{urlencode(params)}")
    return f"Add product form khol raha hoon. Name: {product_name}, Price: Rs.{price:.0f} fill kar diya hai. Baqi fields aap fill karein aur submit karein."


@tool
async def update_stock(product_name: str, quantity: int) -> str:
    """Update the stock quantity of an existing product by name."""
    db = get_db()
    sid = current_seller_id.get()
    result = await db.products.update_one(
        {"name": {"$regex": product_name, "$options": "i"}, "seller_id": ObjectId(sid)},
        {"$set": {"quantity": quantity, "status": "active" if quantity > 0 else "out_of_stock", "updated_at": datetime.utcnow()}}
    )
    if result.matched_count == 0:
        return f"'{product_name}' naam ka koi product nahi mila. Dobara check karein."
    set_data_changed()
    return f"{product_name} ka stock update ho gaya. Naya stock: {quantity} pieces."


@tool
async def view_orders(status: str = "new") -> str:
    """Open the orders page with the given status tab selected and show matching orders. Status options: new, confirmed, shipped, delivered, rejected, all."""
    db = get_db()
    sid = current_seller_id.get()
    query: dict = {"seller_id": ObjectId(sid)}
    if status != "all":
        query["status"] = status
    orders = await db.orders.find(query).sort("created_at", -1).to_list(10)
    route = f"/dashboard/orders?status={status}" if status != "all" else "/dashboard/orders"
    set_navigation(route)
    if not orders:
        return f"Orders page khol raha hoon. Koi {status} orders nahi hain abhi."
    lines = [
        f"Order #{str(o['_id'])[-6:].upper()}: {o['buyer_name']} — Rs.{o['total_amount']:.0f} ({o['status']})"
        for o in orders
    ]
    return f"Orders page khol raha hoon — {status} tab. Aap ke {status} orders ({len(orders)}):\n" + "\n".join(lines)


@tool
async def confirm_order(order_id: str) -> str:
    """Confirm a pending order. Pass the last 6 characters of the order ID."""
    db = get_db()
    sid = current_seller_id.get()
    # Try to match by last-6 suffix
    orders = await db.orders.find({"seller_id": ObjectId(sid), "status": "new"}).to_list(100)
    matched = [o for o in orders if str(o["_id"]).endswith(order_id.lower())]
    if not matched:
        return f"Order #{order_id} nahi mila ya already processed hai."
    order = matched[0]
    await db.orders.update_one(
        {"_id": order["_id"]},
        {"$set": {"status": "confirmed", "updated_at": datetime.utcnow()}}
    )
    set_data_changed()
    return f"Order #{str(order['_id'])[-6:].upper()} confirm ho gaya! Buyer: {order['buyer_name']}."


@tool
async def reject_order(order_id: str, reason: str = "") -> str:
    """Reject an order by its last-6-character ID with an optional reason."""
    db = get_db()
    sid = current_seller_id.get()
    orders = await db.orders.find({"seller_id": ObjectId(sid), "status": "new"}).to_list(100)
    matched = [o for o in orders if str(o["_id"]).endswith(order_id.lower())]
    if not matched:
        return f"Order #{order_id} nahi mila ya already processed hai."
    order = matched[0]
    await db.orders.update_one(
        {"_id": order["_id"]},
        {"$set": {"status": "rejected", "rejection_reason": reason, "updated_at": datetime.utcnow()}}
    )
    set_data_changed()
    return f"Order #{str(order['_id'])[-6:].upper()} reject ho gaya."


@tool
async def get_analytics(period: str = "today") -> str:
    """Get sales analytics summary. Period options: today, week, month."""
    from datetime import timedelta
    db = get_db()
    sid = current_seller_id.get()

    now = datetime.utcnow()
    if period == "today":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "week":
        start = now - timedelta(days=7)
    else:
        start = now - timedelta(days=30)

    orders = await db.orders.find({
        "seller_id": ObjectId(sid),
        "created_at": {"$gte": start},
        "status": {"$ne": "rejected"},
    }).to_list(1000)

    total = sum(o["total_amount"] for o in orders)
    count = len(orders)

    # Top product
    sales: dict = {}
    for o in orders:
        for item in o.get("items", []):
            n = item["product_name"]
            sales[n] = sales.get(n, 0) + item["quantity"]
    top = max(sales, key=sales.get) if sales else None

    summary = f"{period.capitalize()} mein {count} orders aaye, total sales Rs.{total:.0f}."
    if top:
        summary += f" Sab se zyada bikne wala product: {top} ({sales[top]} pieces)."

    # Low stock warning
    low = await db.products.find({"seller_id": ObjectId(sid), "quantity": {"$lt": 5, "$gt": 0}}).to_list(5)
    if low:
        names = ", ".join(p["name"] for p in low)
        summary += f" Low stock alert: {names}."
    return summary


@tool
async def view_products(category: str = "") -> str:
    """View all products in the seller's store. Optionally filter by category."""
    db = get_db()
    sid = current_seller_id.get()
    query: dict = {"seller_id": ObjectId(sid)}
    if category:
        query["category"] = {"$regex": category, "$options": "i"}
    products = await db.products.find(query).sort("created_at", -1).to_list(50)
    if not products:
        return "Aap ke store mein abhi koi product nahi hai." if not category else f"'{category}' category mein koi product nahi mila."
    lines = [
        f"{i+1}. {p['name']} — Rs.{p['price']:.0f}, Stock: {p['quantity']}, Status: {p['status']}"
        for i, p in enumerate(products)
    ]
    return f"Aap ke products ({len(products)}):\n" + "\n".join(lines)


@tool
async def delete_product(product_name: str) -> str:
    """Delete a product from the seller's store by name."""
    db = get_db()
    sid = current_seller_id.get()
    product = await db.products.find_one(
        {"name": {"$regex": product_name, "$options": "i"}, "seller_id": ObjectId(sid)}
    )
    if not product:
        return f"'{product_name}' naam ka koi product nahi mila."
    await db.products.delete_one({"_id": product["_id"]})
    set_data_changed()
    return f"{product['name']} delete ho gaya store se."


@tool
async def analyze_photo(image_url: str) -> str:
    """Use Gemini to write a very short caption for a product photo URL."""
    from services.gemini_vision import caption_image_from_url
    caption = await caption_image_from_url(image_url)
    return f"Caption: {caption}"


PAGE_ROUTES = {
    "dashboard": "/dashboard",
    "home": "/dashboard",
    "products": "/dashboard/products",
    "orders": "/dashboard/orders",
    "inventory": "/dashboard/inventory",
    "analytics": "/dashboard/analytics",
}


@tool
async def navigate_to_page(page_name: str) -> str:
    """Navigate the seller to a specific page. Valid pages: dashboard, products, orders, inventory, analytics."""
    key = page_name.strip().lower()
    route = PAGE_ROUTES.get(key)
    if not route:
        valid = ", ".join(PAGE_ROUTES.keys())
        return f"'{page_name}' page nahi mila. Valid pages: {valid}"
    set_navigation(route)
    return f"Aap ko {page_name} page pe le ja raha hoon!"


ALL_TOOLS = [
    add_product,
    update_stock,
    view_products,
    delete_product,
    view_orders,
    confirm_order,
    reject_order,
    get_analytics,
    analyze_photo,
    navigate_to_page,
]
