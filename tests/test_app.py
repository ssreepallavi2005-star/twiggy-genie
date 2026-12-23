import os; os.environ["DB_PATH"] = ":memory:"
import pytest
from starlette.testclient import TestClient
import core, server

H = {"Accept": "application/json, text/event-stream"}
def test_end_to_end_over_http():
    with TestClient(server.app) as c:
        assert c.post("/mcp", json={}).status_code == 401
        def token(**p): return {**H, "Authorization": "Bearer " + c.post("/api/eval/token", json=p).json()["token"]}
        a, b = token(diet="veg", allergens=["peanut"], city="Bengaluru"), token(diet="veg", city="Bengaluru")
        def call(h, name, **args):
            return c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}).json()["result"]
        tools = c.post("/mcp", headers=a, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).json()["result"]["tools"]
        assert len(tools) == 8 and all("outputSchema" in t for t in tools)
        dish = call(a, "search_restaurants", max_price=300)["structuredContent"]["result"][0]
        assert not call(a, "add_to_cart", dish_id=dish["id"])["isError"]
        assert call(b, "view_cart")["structuredContent"]["items"] == []
        assert call(a, "place_order", confirmation_id="nope")["isError"]
        cid = call(a, "preview_order")["structuredContent"]["confirmation_id"]
        assert call(b, "place_order", confirmation_id=cid)["isError"]
        order = call(a, "place_order", confirmation_id=cid)["structuredContent"]
        assert order["status"] == "PLACED"
        assert call(b, "track_order", order_id=order["order_id"])["isError"]
        assert call(a, "cancel_order", order_id=order["order_id"])["structuredContent"]["status"] == "CANCELLED"

def user(**p): return core.auth(core.signup(None, None, {"city": "Bengaluru", **p}))

def test_guardrails():
    u = user(diet="veg", allergens=["peanuts"])
    for d in core.DS.values():
        if "peanut" in d["allergens"] or d["veg_type"] != "veg":
            with pytest.raises(core.Err): core.add(u, d["id"])
    closed = [d for d in core.DS.values() if not core.RS[d["restaurant_id"]]["is_open"]]
    if closed:
        with pytest.raises(core.Err): core.add(u, closed[0]["id"])

def test_confirmation_expiry_change_and_high_value():
    u = user(diet="nonveg"); d = core.search(u)[0]
    core.add(u, d["id"]); cid = core.preview(u)["confirmation_id"]; core.add(u, d["id"])
    with pytest.raises(core.Err): core.place(u, cid)
    cid = core.preview(u)["confirmation_id"]; core.db.execute("update confirms set expires=0")
    with pytest.raises(core.Err): core.place(u, cid)
    core.set_item(u, d["id"], 50); cid = core.preview(u)["confirmation_id"]
    with pytest.raises(core.Err): core.place(u, cid)
    assert core.place(u, cid, True)["status"] == "PLACED"
