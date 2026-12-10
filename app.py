import os
import re
from decimal import Decimal, InvalidOperation

import requests
from flask import Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import LoginManager, UserMixin, login_user, logout_user, current_user, login_required

from auth import create_token, require_role, USERS

app = Flask(__name__)
#app.secret_key = os.environ.get("FLASK_SECRET_KEY", "dev-only-change-me")
app.secret_key = "poc-secret-key"  # fine for a local PoC

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"

# Catalog endpoint. Override with FAKESTORE_BASE_URL (e.g. a local stub in CI).
FAKE_STORE = os.environ.get("FAKESTORE_BASE_URL", "https://fakestoreapi.com").rstrip("/") + "/products"

# ---------------------------------------------------------------------------
# UI variants (test-only). Same behavior, different hooks/locators, used to
# benchmark the self-healing pipeline. Default "v1" leaves the HTML untouched.
#   v1          -> contract documented in the README (default)
#   v2-rename   -> data-testid values and data-product-id renamed
#   v2-nohook   -> all data-* hooks removed (only text/role/structure remain)
#   v2-restructure -> hooks renamed AND the DOM reorganised (see templates)
# ---------------------------------------------------------------------------
UI_VARIANT = os.environ.get("UI_VARIANT", "v1")
VALID_VARIANTS = {"v1", "v2-rename", "v2-nohook", "v2-restructure"}
if UI_VARIANT not in VALID_VARIANTS:
    raise RuntimeError(f"Unknown UI_VARIANT={UI_VARIANT!r}. Valid: {sorted(VALID_VARIANTS)}")

_TESTID_EXACT = {
    "product-card": "item-card",
    "products-empty": "no-products",
    "cart-link": "nav-cart",
    "cart-row": "line-item",
    "cart-empty": "empty-cart",
    "checkout-btn": "btn-checkout",
    "checkout-name": "input-customer-name",
    "confirm-order": "btn-place-order",
    "order-confirmed": "order-success",
    "flash": "alert",
}
_TESTID_PREFIX = (
    ("add-to-cart-", "btn-add-"),
    ("remove-from-cart-", "btn-del-"),
    ("cart-qty-", "line-qty-"),
)
_TESTID_RE = re.compile(r'data-testid=(["\'])(.*?)\1')
_STRIP_RE = re.compile(r'\sdata-(?:testid|product-id|category)=(["\']).*?\1')


def _rename_testid(value):
    if value in _TESTID_EXACT:
        return _TESTID_EXACT[value]
    for old, new in _TESTID_PREFIX:
        if value.startswith(old):
            return new + value[len(old):]
    return value


def _apply_variant(html):
    if UI_VARIANT in ("v2-rename", "v2-restructure"):
        html = _TESTID_RE.sub(lambda m: f'data-testid={m.group(1)}{_rename_testid(m.group(2))}{m.group(1)}', html)
        return html.replace("data-product-id=", "data-pid=")
    if UI_VARIANT == "v2-nohook":
        return _STRIP_RE.sub("", html)
    return html

@login_manager.user_loader
def load_user(user_id):
    stored = USERS.get(user_id)
    if not stored:
        return None
    _, role = stored
    user = UserMixin()
    user.id = user_id
    user.role = role
    return user

@app.context_processor
def inject_ui_variant():
    # Templates switch markup on this value (only v2-restructure changes the DOM).
    return {"ui_variant": UI_VARIANT}


@app.after_request
def ui_variant_hook(response):
    response.headers["X-UI-Variant"] = UI_VARIANT
    if UI_VARIANT != "v1" and response.mimetype == "text/html" and not response.direct_passthrough:
        response.set_data(_apply_variant(response.get_data(as_text=True)))
    return response

@app.get("/health")
def health():
    return {"status": "ok", "variant": UI_VARIANT}

@app.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    username = data.get("username", "").strip()
    password = data.get("password", "")

    if username not in USERS:
        return jsonify({"error": "Invalid credentials"}), 401

    stored_password, role = USERS[username]
    if password != stored_password:
        return jsonify({"error": "Invalid credentials"}), 401

    # Log the user in for Flask-Login
    user = UserMixin()
    user.id = username
    user.role = role
    login_user(user)

    token = create_token(username, role)
    return jsonify({"token": token, "role": role})


# Admin-only endpoint
@app.get("/admin/dashboard")
@login_required
@require_role("admin")
def admin_dashboard():
    return jsonify({
        "message": "Admin dashboard",
        "user": current_user.id,
        "role": current_user.role
    })

def fetch_products():
    response = requests.get(FAKE_STORE, timeout=10)
    response.raise_for_status()
    return response.json()


def get_cart():
    # Session data is serialized, so store product IDs and quantities only.
    return session.setdefault("cart", {})


@app.get("/")
def products():
    try:
        items = fetch_products()
    except requests.RequestException:
        items = []
        flash("The product catalog is temporarily unavailable.", "error")

    return render_template("products.html", products=items)


@app.post("/cart/add/<int:product_id>")
def add_to_cart(product_id):
    # Validate the ID against the source catalog before adding it.
    try:
        items = fetch_products()
    except requests.RequestException:
        flash("Could not reach the product catalog. Please try again.", "error")
        return redirect(url_for("products"))

    if not any(item["id"] == product_id for item in items):
        abort(404)

    cart = get_cart()
    key = str(product_id)
    cart[key] = int(cart.get(key, 0)) + 1
    session.modified = True
    flash("Added to cart.", "success")
    return redirect(url_for("products"))


@app.get("/cart")
def cart():
    try:
        catalog = {str(item["id"]): item for item in fetch_products()}
    except requests.RequestException:
        catalog = {}
        flash("Could not load product details for your cart.", "error")

    cart_items = []
    total = Decimal("0.00")

    for product_id, quantity in get_cart().items():
        product = catalog.get(product_id)
        if not product:
            continue

        price = Decimal(str(product["price"]))
        quantity = int(quantity)
        total += price * quantity
        cart_items.append({
            "product": product,
            "quantity": quantity,
            "subtotal": price * quantity,
        })

    return render_template("cart.html", cart_items=cart_items, total=total)


@app.post("/cart/remove/<int:product_id>")
def remove_from_cart(product_id):
    get_cart().pop(str(product_id), None)
    session.modified = True
    return redirect(url_for("cart"))


@app.route("/checkout", methods=["GET", "POST"])
def checkout():
    if not get_cart():
        flash("Your cart is empty.", "error")
        return redirect(url_for("products"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("Please enter your name.", "error")
            return redirect(url_for("checkout"))

        session.pop("cart", None)
        return render_template("checkout.html", order_name=name, completed=True)

    return render_template("checkout.html", completed=False)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
