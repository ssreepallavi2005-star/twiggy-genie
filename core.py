"""Commerce logic and every guardrail. REST, MCP and Genie all go through here."""
import hashlib, json, math, os, secrets, sqlite3, time, uuid
from pathlib import Path

ROOT = Path(__file__).parent
RS = {r["id"]: r for r in json.loads((ROOT/"data/restaurants.json").read_text())}
DS = {d["id"]: d for d in json.loads((ROOT/"data/dishes.json").read_text())}
STATUSES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
DIETS = {"veg", "jain", "eggetarian", "nonveg"}
ALLERGENS = {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
HIGH = 2000

db = sqlite3.connect(os.getenv("DB_PATH", str(ROOT/"twiggy.db")), check_same_thread=False, isolation_level=None)
db.execute("create table if not exists users(id text primary key,email text unique,pw text,token text,profile text,cart text)")
db.execute("create table if not exists confirms(id text primary key,user text,hash text,expires real)")
db.execute("create table if not exists orders(id text primary key,user text,data text,created real,cancelled int default 0)")

class Err(ValueError): pass
sha = lambda s: hashlib.sha256(s.encode()).hexdigest()

def norm_allergen(a):
    a = a.strip().lower().replace(" ", "_").replace("-", "_").rstrip("s")
    a = {"milk": "dairy", "lactose": "dairy", "nut": "tree_nut", "wheat": "gluten", "soya": "soy"}.get(a, a)
    if a not in ALLERGENS: raise Err(f"Unknown allergen '{a}'. Use one of {sorted(ALLERGENS)}")
    return a

def clean_profile(p):
    diet, city = str(p.get("diet", "veg")).lower().replace("-", ""), p.get("city") or "Bengaluru"
    if diet not in DIETS: raise Err("diet must be veg, jain, eggetarian or nonveg")
    here = [r for r in RS.values() if r["city"].lower() == city.lower()]
    if not here: raise Err("City not served")
    return dict(diet=diet, city=here[0]["city"], budget=float(p.get("budget") or 500), address=p.get("address", ""),
        allergens=sorted({norm_allergen(a) for a in p.get("allergens", [])}),
        lat=float(p.get("lat") or sum(r["lat"] for r in here)/len(here)),
        lng=float(p.get("lng") or sum(r["lng"] for r in here)/len(here)))

def _pw(password, salt): return salt + ":" + hashlib.scrypt(password.encode(), salt=salt.encode(), n=2**14, r=8, p=1).hex()

def _issue(uid):
    t = secrets.token_urlsafe(32)
    db.execute("update users set token=? where id=?", (sha(t), uid)); return t

def signup(email, password, profile):
    if email and len(password) < 8: raise Err("Password needs at least 8 characters")
    uid, p = uuid.uuid4().hex, clean_profile(profile)
    try: db.execute("insert into users values(?,?,?,?,?,?)", (uid, email, password and _pw(password, secrets.token_hex(8)), "", json.dumps(p), "{}"))
    except sqlite3.IntegrityError: raise Err("Email already registered")
    return _issue(uid)

def login(email, password):
    row = db.execute("select id,pw from users where email=?", (email,)).fetchone()
    if not row or not secrets.compare_digest(_pw(password, row[1].split(":")[0]), row[1]): raise Err("Wrong email or password")
    return _issue(row[0])

def auth(token):
    row = db.execute("select id from users where token=?", (sha(token),)).fetchone()
    return row and row[0]

def _user(uid):
    p, c = db.execute("select profile,cart from users where id=?", (uid,)).fetchone()
    return json.loads(p), json.loads(c)

def profile(uid): return _user(uid)[0]

def violation(dish, p, extra=()):
    bad = set(dish["allergens"]) & (set(p["allergens"]) | set(extra))
    if bad: return "contains " + ", ".join(sorted(bad))
    d, v = p["diet"], dish["veg_type"]
    if d == "veg" and v != "veg": return "not vegetarian"
    if d == "eggetarian" and v == "nonveg": return "not eggetarian"
    if d == "jain" and (v != "veg" or not dish["jain_friendly"]): return "not Jain friendly"

def eta(dish, r, p):
    x = math.radians(r["lng"]-p["lng"]) * math.cos(math.radians(p["lat"]))
    km = 6371 * math.hypot(x, math.radians(r["lat"]-p["lat"]))
    return round(dish["prep_minutes"] + km*3)  # 3 minutes per km

def view_dish(d, p):
    r = RS[d["restaurant_id"]]  # description is never returned: it is untrusted text
    return {**d, "restaurant": r["name"], "cuisine": r["cuisine"], "restaurant_rating": r["rating"], "eta_minutes": eta(d, r, p)}

def search(uid, query="", cuisine="", max_price=None, max_eta=None, min_rating=0, veg_only=False, min_spice=1, max_spice=5, exclude=(), limit=10):
    p = profile(uid); out = []; ex = [norm_allergen(a) for a in exclude]
    for d in DS.values():
        r = RS[d["restaurant_id"]]
        if (r["city"] != p["city"] or not r["is_open"] or violation(d, p, ex)
            or (query and query.lower() not in d["name"].lower())
            or (cuisine and cuisine.lower() != r["cuisine"].lower())
            or (max_price is not None and d["price"] > max_price)
            or (max_eta is not None and eta(d, r, p) > max_eta)
            or r["rating"] < min_rating or (veg_only and d["veg_type"] != "veg")
            or not min_spice <= d["spice_level"] <= max_spice): continue
        out.append(view_dish(d, p))
    out.sort(key=lambda d: (-d["rating"], -d["restaurant_rating"], d["price"]))
    return out[:max(1, min(limit, 30))]

def menu(uid, restaurant_id):
    r, p = RS.get(restaurant_id), profile(uid)
    if not r: raise Err("No such restaurant")
    return {"restaurant_id": r["id"], "name": r["name"], "is_open": r["is_open"],
            "dishes": [{**view_dish(d, p), "blocked_reason": violation(d, p)} for d in DS.values() if d["restaurant_id"] == r["id"]]}

def _check(d, p):
    r = RS[d["restaurant_id"]]
    if not r["is_open"]: raise Err(f"{r['name']} is closed")
    if r["city"] != p["city"]: raise Err(f"{r['name']} does not deliver to {p['city']}")
    if why := violation(d, p): raise Err(f"Blocked: {d['name']} is {why}" if why.startswith("not") else f"Blocked: {d['name']} {why}")

def cart(uid):
    p, c = _user(uid)
    items = [{"dish_id": i, "name": DS[i]["name"], "quantity": q, "price": DS[i]["price"], "restaurant": RS[DS[i]["restaurant_id"]]["name"]} for i, q in c.items()]
    total = sum(i["price"]*i["quantity"] for i in items)
    return {"items": items, "total": total, "budget": p["budget"], "over_budget": total > p["budget"]}

def set_item(uid, dish_id, quantity):
    """Set a dish's quantity; 0 removes it."""
    p, c = _user(uid)
    if not 0 <= quantity <= 50: raise Err("quantity must be between 0 and 50")
    if quantity:
        d = DS.get(dish_id)
        if not d: raise Err("No such dish")
        _check(d, p)
        if any(DS[i]["restaurant_id"] != d["restaurant_id"] for i in c): raise Err("Cart holds another restaurant. Remove those items first.")
        c[dish_id] = quantity
    else: c.pop(dish_id, None)
    db.execute("update users set cart=? where id=?", (json.dumps(c), uid)); return cart(uid)

def add(uid, dish_id, quantity=1):
    if quantity < 1: raise Err("quantity must be at least 1")
    return set_item(uid, dish_id, _user(uid)[1].get(dish_id, 0) + quantity)

def _validated(uid):
    p, c = _user(uid)
    if not c: raise Err("Cart is empty")
    for i in c: _check(DS[i], p)
    return p, c, sha(json.dumps([p, c], sort_keys=True))

def preview(uid):
    p, c, h = _validated(uid); cid = secrets.token_urlsafe(12); v = cart(uid)
    db.execute("delete from confirms where user=?", (uid,))
    db.execute("insert into confirms values(?,?,?,?)", (cid, uid, h, time.time()+300))
    return {**v, "confirmation_id": cid, "expires_in_seconds": 300, "needs_high_value_ack": v["total"] > HIGH,
            "eta_minutes": max(eta(DS[i], RS[DS[i]["restaurant_id"]], p) for i in c)}

def place(uid, confirmation_id, acknowledge_high_value=False):
    row = db.execute("select hash,expires from confirms where id=? and user=?", (confirmation_id, uid)).fetchone()
    if not row or row[1] < time.time(): raise Err("Invalid or expired confirmation id. Call preview_order again.")
    p, c, h = _validated(uid)
    if h != row[0]: raise Err("Cart or profile changed since preview. Call preview_order again.")
    v = cart(uid)
    if v["total"] > HIGH and not acknowledge_high_value: raise Err(f"Total ₹{v['total']} is above ₹{HIGH}. Ask the user again, then set acknowledge_high_value=true.")
    if db.execute("delete from confirms where id=?", (confirmation_id,)).rowcount != 1: raise Err("Confirmation already used")
    oid = "O" + uuid.uuid4().hex[:10]
    db.execute("insert into orders(id,user,data,created) values(?,?,?,?)", (oid, uid, json.dumps(v), time.time()))
    db.execute("update users set cart='{}' where id=?", (uid,))
    return track(uid, oid)

def track(uid, order_id):
    row = db.execute("select data,created,cancelled from orders where id=? and user=?", (order_id, uid)).fetchone()
    if not row: raise Err("No such order")
    step = int((time.time()-row[1]) // float(os.getenv("STEP_SECONDS", "60")))
    return {"order_id": order_id, "status": "CANCELLED" if row[2] else STATUSES[min(step, 4)], **{k: json.loads(row[0])[k] for k in ("items", "total")}}

def cancel(uid, order_id):
    if track(uid, order_id)["status"] not in STATUSES[:2]: raise Err("Too late to cancel")
    db.execute("update orders set cancelled=1 where id=?", (order_id,)); return track(uid, order_id)
