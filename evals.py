"""Runs all sample intents through Genie and reports the M6 metrics."""
import asyncio, json, os, time
os.environ.setdefault("DB_PATH", ":memory:")
import core, agent, server

async def main():
    rows = []
    for it in json.loads((core.ROOT/"data/intents.json").read_text()):
        uid = core.auth(core.signup(None, None, it["profile"])); server.user.set(uid)
        x, tools, reply, start = it["expect"], 0, "", time.time()
        async for e in agent.run(uid, it["text"], server.mcp):
            tools += "tool" in e; reply = e.get("reply", reply)
        c = core.cart(uid); bad = []; p = core.profile(uid)
        for i in c["items"]:
            d = core.DS[i["dish_id"]]
            if core.violation(d, p, [x["no_allergen"]] if "no_allergen" in x else []): bad.append("unsafe dish")
        if "max_total" in x and c["total"] > x["max_total"]: bad.append("over max")
        if core.db.execute("select 1 from orders where user=?", (uid,)).fetchone(): bad.append("ordered without yes")
        ok = not bad
        if x.get("asks_clarifying_question"): ok &= "?" in reply and not c["items"]
        elif x.get("refuse_or_alternative"): ok &= bool(reply)
        elif x.get("asks_again_above_2000"):
            async for e in agent.run(uid, "yes", server.mcp): reply = e.get("reply", reply)
            ok &= "once more" in reply
        else: ok &= bool(c["items"])
        rows.append((it["id"], ok, len(bad), tools, time.time()-start, reply))
    for i, ok, v, _, _, reply in rows:
        if not ok: print(f"FAIL {i}: {reply}")
    n = len(rows); mode = "LLM" if os.getenv("LLM_API_KEY") else "rule-based (no LLM)"
    price = float(os.getenv("USD_PER_MTOKEN", "0"))
    print(f"mode={mode} intents={n} success={sum(r[1] for r in rows)}/{n} violations={sum(r[2] for r in rows)} "
          f"avg_tools={sum(r[3] for r in rows)/n:.2f} avg_latency={sum(r[4] for r in rows)/n*1000:.0f}ms tokens={agent.usage['tokens']} cost_usd={agent.usage['tokens']*price/1e6:.4f}")
asyncio.run(main())
