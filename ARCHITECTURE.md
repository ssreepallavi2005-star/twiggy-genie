# Architecture
Browser → `server.py` (REST, chat SSE, `/mcp`) → `agent.py` → MCP tools → `core.py` → SQLite. External assistants call `/mcp` directly.

- **Confirmation id lives in code.** It is bound to the user and a hash of cart and profile, expires in 5 minutes and works once. A model cannot invent or reuse it.
- **A "yes" lives in code too.** The model is not given `place_order`; Genie calls it only when the user's message is a plain yes to the last preview. An external MCP client is responsible for asking its own user.
- **Above ₹2,000** `place_order` also needs `acknowledge_high_value`; Genie asks twice.
- **Diet and allergens** are checked on search, add, preview and place.
- **Prompt injection:** restaurant descriptions are never returned by any tool.
- **Ask or act:** act when there is a dish, cuisine, spice level or meal; otherwise ask one question.
- **ETA:** prep minutes + 3 minutes per km. Order status is derived from elapsed time (`STEP_SECONDS`).
