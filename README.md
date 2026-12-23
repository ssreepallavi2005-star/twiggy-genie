# Twiggy Genie
```
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
uvicorn server:app --port 8000                    # web app: http://localhost:8000
pytest -q
python evals.py
```
## Test token and MCP
```
curl -X POST localhost:8000/api/eval/token -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
npx @modelcontextprotocol/inspector   # Streamable HTTP, http://localhost:8000/mcp, header: Authorization: Bearer <token>
```
Cursor `mcp.json`: `{"mcpServers":{"twiggy":{"url":"http://localhost:8000/mcp","headers":{"Authorization":"Bearer <token>"}}}}`

## LLM (optional)
Set `LLM_API_KEY` (default: Groq). `LLM_BASE_URL` and `LLM_MODEL` select any OpenAI-compatible provider. Without a key Genie uses a limited rule-based parser.

## Eval results (rule-based, 40 intents)
success 35/40, constraint violations 0, average tool calls 1.75, latency about 1 ms, cost $0. These numbers do not measure an LLM.
The checks are automatic and lenient for "refuse or alternative" (any reply without a violation passes).
The 5 failures (5, 15, 20, 29, 34) ask for dishes the dataset does not have in that city. Genie says nothing matches, but the scorer expects a cart.

## Limits
- SQLite; chat memory is per process, so run one worker.
- Closed means `is_open: false`; `open_hours` is not enforced.
- The LLM path has not been run against a real model.
- Not built: preference memory, pushed order tracking, bonus features.
- `/api/eval/token` is public, as the test contract requires. Use HTTPS when deployed.

## Deploy
Any Python host. Start command: `uvicorn server:app --host 0.0.0.0 --port $PORT`. Use a persistent disk and set `DB_PATH`.
