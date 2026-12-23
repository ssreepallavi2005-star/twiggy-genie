"""One ASGI app: REST API, MCP server at /mcp, and the Genie web page."""
import contextvars, json
from typing import Any
from typing_extensions import TypedDict
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse, FileResponse, StreamingResponse
import core, agent

user = contextvars.ContextVar("user")
mcp = FastMCP("twiggy", stateless_http=True, json_response=True,
              transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

class Item(TypedDict):
    dish_id: str; name: str; quantity: int; price: int; restaurant: str
class Cart(TypedDict):
    items: list[Item]; total: int; budget: float; over_budget: bool
class Preview(Cart):
    confirmation_id: str; expires_in_seconds: int; needs_high_value_ack: bool; eta_minutes: int
class Order(TypedDict):
    order_id: str; status: str; items: list[Item]; total: int
class Menu(TypedDict):
    restaurant_id: str; name: str; is_open: bool; dishes: list[dict[str, Any]]

@mcp.tool()
def search_restaurants(query: str = "", cuisine: str = "", max_price: int | None = None, max_eta: int | None = None, min_rating: float = 0, veg_only: bool = False, min_spice: int = 1, max_spice: int = 5, exclude_allergens: list[str] | None = None, limit: int = 10) -> list[dict[str, Any]]:
    """Find safe dishes and their restaurants in the user's city. Already filtered by the user's diet and allergens."""
    return core.search(user.get(), query, cuisine, max_price, max_eta, min_rating, veg_only, min_spice, max_spice, exclude_allergens or [], limit)
@mcp.tool()
def get_menu(restaurant_id: str) -> Menu:
    """Menu of one restaurant; unsafe dishes carry blocked_reason."""
    return core.menu(user.get(), restaurant_id)
@mcp.tool()
def add_to_cart(dish_id: str, quantity: int = 1) -> Cart:
    """Add a dish to the cart."""
    return core.add(user.get(), dish_id, quantity)
@mcp.tool()
def view_cart() -> Cart:
    """Show the cart."""
    return core.cart(user.get())
@mcp.tool()
def preview_order() -> Preview:
    """Preview the order. Show it to the user and wait for a yes before place_order."""
    return core.preview(user.get())
@mcp.tool()
def place_order(confirmation_id: str, acknowledge_high_value: bool = False) -> Order:
    """Place the previewed order, only after the user said yes. Above ₹2000 ask a second time."""
    return core.place(user.get(), confirmation_id, acknowledge_high_value)
@mcp.tool()
def track_order(order_id: str) -> Order:
    """Order status."""
    return core.track(user.get(), order_id)
@mcp.tool()
def cancel_order(order_id: str) -> Order:
    """Cancel before preparation starts."""
    return core.cancel(user.get(), order_id)

def api(path, methods=("POST",), public=False):
    def wrap(fn):
        async def handler(req):
            try:
                body = await req.json() if req.method in ("POST", "PUT") else dict(req.query_params)
                if not public: body["_uid"] = user.get()
                return JSONResponse(fn(body))
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                return JSONResponse({"error": str(e)}, 400)
        mcp.custom_route(path, methods=list(methods))(handler); return fn
    return wrap

api("/api/eval/token", public=True)(lambda b: {"token": core.signup(None, None, b)})
api("/api/signup", public=True)(lambda b: {"token": core.signup(b["email"].strip().lower(), b["password"], b["profile"])})
api("/api/login", public=True)(lambda b: {"token": core.login(b["email"].strip().lower(), b["password"])})
api("/api/me", ["GET"])(lambda b: {"profile": core.profile(b["_uid"]), "cart": core.cart(b["_uid"])})
api("/api/search", ["GET"])(lambda b: core.search(b["_uid"], b.get("query", ""), b.get("cuisine", ""), int(b["max_price"]) if "max_price" in b else None, int(b["max_eta"]) if "max_eta" in b else None, float(b.get("min_rating", 0)), b.get("veg_only") == "true"))
api("/api/menu", ["GET"])(lambda b: core.menu(b["_uid"], b["restaurant_id"]))
api("/api/cart", ["PUT"])(lambda b: core.set_item(b["_uid"], b["dish_id"], int(b["quantity"])))

@mcp.custom_route("/api/chat", methods=["POST"])
async def chat(req):
    try: message = str((await req.json())["message"])[:1000]
    except (ValueError, KeyError, TypeError): return JSONResponse({"error": "message required"}, 400)
    uid = user.get()
    async def stream():
        async for event in agent.run(uid, message, mcp):
            yield f"data: {json.dumps(event)}\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream")

@mcp.custom_route("/", methods=["GET"])
async def home(req): return FileResponse(core.ROOT/"static/index.html")

inner = mcp.streamable_http_app()
PUBLIC = {"/", "/api/eval/token", "/api/signup", "/api/login"}

async def app(scope, receive, send):
    if scope["type"] == "http" and scope["path"] not in PUBLIC:
        header = dict(scope["headers"]).get(b"authorization", b"").decode("latin1")
        uid = header.startswith("Bearer ") and core.auth(header[7:])
        if not uid: return await JSONResponse({"error": "Missing or invalid bearer token"}, 401)(scope, receive, send)
        user.set(uid)
    await inner(scope, receive, send)
