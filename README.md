<p align="center">
  <img src="docs/logo.svg" width="128" alt="HiveMind logo" />
</p>

<h1 align="center">HiveMind</h1>

<p align="center">
  <em>One shared memory for many minds.</em>
</p>

![Python](https://img.shields.io/badge/Python-3.12%2B-blue)
![Flask](https://img.shields.io/badge/Flask-3.1.3-black)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED)
![Browser extension](https://img.shields.io/badge/Extension-Manifest%20V3-orange)
![License](https://img.shields.io/badge/License-MIT-green)

> A tiny local memory service for LLMs and agents: record what happened in a
> cloud chat in your browser, store it under a simple key, and let any model
> or agent read it back later over plain HTTP.

> **Written entirely with a local LLM.** This project was created with a
> **Qwen3** model running locally on the author's own machine — no cloud LLM
> was used to write the original code. The idea: a small model running at
> home can write the glue (a Flask API and a browser extension) that gives
> cloud models a memory they don't have on their own.

---

## What it is

Cloud LLMs are stateless across chats: close the tab and the conversation is
gone from the model's point of view. HiveMind gives them somewhere
to put things — and, just as importantly, gives *you* one shared place where
several models/agents can read and write the same memory.

It has three parts:

| Part | File(s) | Role |
| --- | --- | --- |
| **API server** | `run_server.py` | Flask HTTP API that stores JSON values under keys |
| **Web GUI** | `templates/index.html` | Three pages at `/`: Chats (by model), Graph (Obsidian-style web), Stats |
| **Browser extension** | `manifest.json`, `popup.html`, `popup.js`, `background.js` | "HiveMind" — saves the readable text of the current tab (e.g. a chat with a cloud model) to the API |

Anything that can speak HTTP — a local LLM, a cloud agent, a script, the
extension — can use the same API, so multiple models/agents can share one
memory by using different key prefixes (for example `agent-a/...`,
`agent-b/...`).

## How it works

```mermaid
flowchart LR
    subgraph Browser
        U["You, chatting with a<br/>cloud model in a tab"]
        P["HiveMind popup<br/>(popup.js)"]
        B["Background worker<br/>(background.js)"]
        U -->|"click extension,<br/>hit Save"| P
        P -->|"readable page text<br/>(document.body.innerText)"| B
    end

    subgraph Server["HiveMind server (Flask, port 5000)"]
        A["POST /memory/&lt;key&gt;"]
        S[("In-memory store<br/>key → JSON value")]
        A --> S
    end

    B -->|"POST http://127.0.0.1:5000/memory/&lt;key&gt;"| A

    L["Local LLM / cloud agent / script"] -->|"GET /memory/&lt;key&gt;"| S
    L -->|"POST /memory/&lt;key&gt;"| S
```

### 1. Recording a cloud chat (extension → server)

1. You open a chat with a cloud model and click the **HiveMind**
   toolbar button.
2. The popup (`popup.js`) asks the active tab for its readable text with
   `chrome.scripting.executeScript` (`document.body.innerText`).
3. You optionally type a memory key such as `chatgpt/session-1`. Leave it
   blank and one is generated for you (`<hostname>-<timestamp>`).
4. The popup hands the text to the background service worker
   (`background.js`), which `POST`s it to
   `http://127.0.0.1:5000/memory/<key>`. Sending from the worker (rather
   than the popup) means the save still finishes if the popup closes.
5. The server stores the JSON value under that key and replies
   `201 {"status": "success", "key": "..."}`.

What a recorded entry looks like:

```json
{
  "text": "...the readable text of the page...",
  "url": "https://chat.example.com/c/abc123",
  "title": "Chat title",
  "recordedAt": "2027-01-01T12:00:00.000Z",
  "source": "hivemind-extension"
}
```

Note: the extension saves the page's whole readable text — it does not try to
parse individual chat bubbles out of a specific provider's UI. Same key used
twice **overwrites** the previous value; use a fresh key (or the auto-generated
one) to keep separate snapshots.

### 2. Recalling memory (agent/LLM → server)

Any HTTP client can read memory back. For example, an agent with a
"fetch a URL" tool can simply be pointed at `GET /memory/<key>`:

```bash
curl http://127.0.0.1:5000/memory/chatgpt/session-1
```

Because keys may contain slashes, keys double as namespaces:
`chatgpt/session-1`, `agent-a/notes`, `user/preferences` and so on.
`GET /memory` lists every key currently stored.

### 3. The store itself

Deliberately boring: a Python `dict` mapping `key → JSON value`, held in the
server process's memory. No database, no configuration, nothing to set up —
which also means **data is lost when the server restarts** (see
[Limitations](#security--limitations)). The roadmap section lists persistence
as the first planned upgrade.

## Web GUI

<http://localhost:5000> serves a three-page web UI (top-bar tabs:
**Chats**, **Graph**, **Stats**). Models/agents are discovered from key
prefixes (`chatgpt/...`, `agent-a/...`, `claude/...`, plus **Ungrouped**
for top-level keys), so the more models you connect, the more columns
and tabs appear — the page polls every 10 seconds and picks new ones up
on its own (**Refresh** forces it).

![HiveMind chats page](docs/chats.png)

### Chats (home page)

- **Model columns, sideways scroll:** one column per model, laid out
  left-to-right in a horizontally scrolling strip. Each column header
  shows the model name and chat count, with a **search box under the
  name** that filters only that column's chats.
- Each column lists that model's long-term saved chats, most recent
  first (cards show title, key, snippet, date and link count; clicking
  one opens the detail panel).
- Underneath, a full-width **Recent chats** feed runs to the end of the
  page: every model's chats mixed together, newest first.

### Graph

- The Obsidian-style web: each memory is a dot, related dots are joined
  by lines, laid out by a small physics simulation in the page (nodes
  repel, links act as springs, weak pull to the centre) that settles on
  its own and can be rearranged by hand — drag nodes, pan, scroll to
  zoom, double-click (or **Reset view**) to refit.
- **Links** come from shared namespaces (`chatgpt/session-1` →
  `chatgpt`) and from mentions: if an entry's text mentions another key —
  in full (`chatgpt/session-1`) or by its leaf name as a whole word
  (`session-2`) — the two are joined. This is the same data returned by
  `GET /graph`.
- The vertical model tab bar scopes the graph to one model's memory:
  its own entries are full-strength, memories from other models that
  link into it stay visible as dimmed "ghost" nodes. Hover lights up a
  node's neighbourhood; click opens the detail panel (text/metadata,
  clickable links, delete). The tab toolbar has its own scoped search.

### Stats

- Tiles for total memories, models connected, links and stored size,
  a **By model** breakdown (chat counts as bars, links per model,
  latest activity), **Activity** (dated vs undated, last-30-days,
  mention vs namespace links, extension vs API saves) and a clickable
  **Most connected** list.

### Search (everywhere)

The top-bar search covers everything — keys, labels and entry text —
with a keyboard-navigable results dropdown (arrow keys + Enter; `/`
focuses it). Picking a result jumps to that entry (Chats column/card,
or model tab + node on the Graph page) and opens it. The detail panel
is shared across pages.

The GUI is a single self-contained page (`templates/index.html`, vanilla
JS/canvas, no CDN or build step), so it works offline inside the Docker
image exactly as it does locally.

## Build & run from source

You need **one** of these toolchains (the CLI and browser extension then
work against either):

| Way | You need |
| --- | --- |
| Docker | Docker Engine with Compose v2 (`docker compose`), or Podman + `podman compose` |
| Plain Python | Python 3.9+ (3.12 recommended). The server's only dependency is Flask (`requirements.txt`); the CLI needs nothing beyond the standard library |
| Browser extension (optional) | A Chromium-based browser (Chrome, Edge, Brave, …) and a server running on port 5000 |

Clone the repo and build/run it:

```bash
git clone https://github.com/ShortseeXD/hivemind.git
cd hivemind
```

### Option A — Docker (recommended)

```bash
docker compose up --build
```

Then check it is alive:

```bash
curl http://localhost:5000/health
# {"status":"ok"}
```

Stop it with `Ctrl+C`, or `docker compose down`. Then open
<http://localhost:5000> in a browser for the Chats / Graph / Stats pages.
(`docker compose logs -f` tails the server; memories are in-memory only,
so a restart starts empty.)

### Option B — plain Python

Requires Python 3.9+ (3.12 recommended):

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run_server.py
```

The server listens on `http://127.0.0.1:5000` (all interfaces, port 5000).
Stop it with `Ctrl+C`.

### Configuration

| Setting | Where | Default |
| --- | --- | --- |
| Server port | `PORT` env var (Python run) / `ports:` in `docker-compose.yml` | `5000` |
| CLI server URL | `--base-url` flag or `HIVEMIND_URL` env var | `http://127.0.0.1:5000` |
| Extension server URL | `MEMORY_API_BASE` at the top of `background.js` (then reload the extension) | `http://127.0.0.1:5000` |

Storage is in-memory either way: restarting the server/container wipes
all memories. There is no database file to build or migrate.

> The Flask development server is fine for local use. Don't expose this port
> to the internet — there is intentionally no authentication (see
> [Limitations](#security--limitations)).

## Using the browser extension

Requires a Chromium-based browser (Chrome, Edge, Brave, …) and the server
running on port 5000.

1. Clone/download this repo.
2. Open `chrome://extensions` (or `edge://extensions`).
3. Turn on **Developer mode**.
4. Choose **Load unpacked** and select this project folder.
5. Pin **HiveMind** to the toolbar.
6. Open any page — for example a chat with a cloud model — click the
   extension button, optionally name the memory key, and click
   **Save page to memory**. The popup confirms with
   `Saved under key "<key>".`

If the popup says it could not reach the server, the API is probably not
running (or is on a different port — the extension expects
`http://127.0.0.1:5000`; change `MEMORY_API_BASE` in `background.js` and
reload the extension in `chrome://extensions` if yours differs).

## Command line (CLI)

For terminal use there is `hivemind.py` — a single-file client with no
dependencies beyond Python 3.9+ (`./hivemind.py` needs the execute bit,
shown below; `python3 hivemind.py …` always works):

```bash
chmod +x hivemind.py                       # once, after cloning
./hivemind.py --help

# optional: put it on your PATH
ln -s "$PWD/hivemind.py" ~/.local/bin/hivemind
```

It talks to a running server (Docker or plain Python — see above) at
`http://127.0.0.1:5000` by default; override with `--base-url URL` or
`HIVEMIND_URL=https://… ./hivemind.py …`. Inside the Docker container it
also works: `docker compose exec hivemind python hivemind.py status`.

```bash
./hivemind.py status                       # health + totals
./hivemind.py models                       # models/namespaces + chat counts
./hivemind.py list                         # all memories, most recent first
./hivemind.py list chatgpt --limit 5       # one model only ('ungrouped' works too)
./hivemind.py search postgres              # keys, labels AND entry text, all models
./hivemind.py show chatgpt/session-1       # print one entry (text + meta)
./hivemind.py stats                        # totals, per-model bars, activity
```

Saving memories — note the key prefix *is* the model, so a new prefix
(`claude/...`) creates a new model column/tab in the GUI:

```bash
./hivemind.py add agent-a/todos --text "follow up tomorrow"
echo "piped notes" | ./hivemind.py add inbox/quick --stdin
./hivemind.py add project/notes --file notes.md --title "Sprint notes"
./hivemind.py add preferences --json '{"theme": "dark"}'
./hivemind.py delete agent-a/todos        # asks first; --yes skips the prompt
```

`list`, `search`, `show`, `models`, `status` and `stats` accept `--json`
for machine-readable output. Errors (server down, missing key, invalid
JSON) print a short message and exit non-zero (`1` server/HTTP,
`2` bad input).

## API reference

Base URL: `http://127.0.0.1:5000`

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Web GUI — Chats / Graph / Stats pages (see [Web GUI](#web-gui)) |
| `GET` | `/api` | Service info and endpoint list (JSON) |
| `GET` | `/graph` | Graph data for the GUI: nodes, links, counts (JSON) |
| `GET` | `/health` | `{"status": "ok"}` |
| `GET` | `/memory` | List all keys: `{"keys": [...], "count": n}` |
| `GET` | `/memory/<key>` | Return the stored JSON value |
| `POST` | `/memory/<key>` | Store a JSON body under `<key>` (overwrites) |
| `DELETE` | `/memory/<key>` | Delete `<key>` |

Keys may contain slashes (`/memory/chatgpt/session-1`) — use them as
namespaces. URL-sensitive characters should be URL-encoded per path segment.

### Examples

Save a memory:

```bash
curl -X POST http://127.0.0.1:5000/memory/greeting \
  -H 'Content-Type: application/json' \
  -d '{"hello": "world"}'
# {"key":"greeting","status":"success"}   (HTTP 201)
```

Read it back:

```bash
curl http://127.0.0.1:5000/memory/greeting
# {"hello": "world"}
```

List and delete:

```bash
curl http://127.0.0.1:5000/memory
# {"count":1,"keys":["greeting"]}

curl -X DELETE http://127.0.0.1:5000/memory/greeting
# {"key":"greeting","status":"deleted"}
```

Errors are JSON too: reading or deleting a missing key returns
`404 {"error": "key not found", "key": "..."}`, and posting a body that is not
valid JSON returns `400 {"error": "request body must be valid JSON"}`.

The API sends permissive CORS headers (`Access-Control-Allow-Origin: *`), so
browser pages and extensions on other origins can call it — convenient
locally, and another reason not to expose it beyond your own machine.

### Connecting an LLM/agent from Python

No extra dependencies needed (`urllib` is in the standard library):

```python
import json
import urllib.request

BASE = "http://127.0.0.1:5000"

def save(key: str, value: dict) -> None:
    req = urllib.request.Request(
        f"{BASE}/memory/{key}",
        data=json.dumps(value).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    urllib.request.urlopen(req)

def recall(key: str):
    with urllib.request.urlopen(f"{BASE}/memory/{key}") as resp:
        return json.loads(resp.read())

save("agent-a/goal", {"goal": "summarise today's chats"})
print(recall("agent-a/goal"))
```

## Project structure

```
hivemind/
├── run_server.py        # Flask API (key/value memory store)
├── hivemind.py          # Terminal CLI (stdlib-only client for the API)
├── requirements.txt     # Python dependencies (Flask)
├── Dockerfile           # Container image for the API
├── docker-compose.yml   # One-command `docker compose up`
├── manifest.json        # Browser extension manifest (Manifest V3)
├── background.js        # Extension service worker: POSTs saves to the API
├── popup.html           # Extension popup UI
├── popup.js             # Popup logic: extracts page text, triggers save
├── icon16.png           # Extension icons
├── icon48.png
├── templates/
│   └── index.html       # Web GUI: Chats columns + Graph + Stats pages
├── docs/
│   ├── logo.svg         # Logo (mark used in this README and the GUI header)
│   ├── logo.png         # Logo, 512px PNG render
│   └── chats.png        # Screenshot used in this README
└── LICENSE              # MIT
```

## Security & limitations

This is a local-first tool and is intentionally minimal. Please understand
these limits before relying on it:

- **No authentication or TLS.** Anyone who can reach port 5000 can read,
  overwrite, or delete every key — and CORS is wide open. Bind it to
  localhost/VPN only; never expose it to the public internet.
- **Volatile storage.** Memory lives in a Python `dict` in the server
  process. Restarting the server (or the container) wipes it. There is no
  persistence, backup, or size limit beyond available RAM.
- **Plain-text snapshots.** The extension saves a page's `innerText` —
  everything readable included. Review what you record before saving it
  anywhere; recorded text may contain sensitive conversation content.
- **Single instance, development server.** One Flask process, no queueing,
  no semantic search — recall is exact-key `GET`, nothing smarter.
- **Extension scope.** The extension requests the `activeTab`, `scripting`,
  and `tabs` permissions plus host access to the local API only. It reads a
  tab's text only when you click **Save**, and only sends it to your local
  `127.0.0.1:5000` server.

## Troubleshooting

| Symptom | Likely cause / fix |
| --- | --- |
| `curl .../health` fails | Server isn't running, or `PORT` differs. Start it with `docker compose up --build` or `python run_server.py`. |
| Popup: *"Could not reach the memory server"* | API not running on `127.0.0.1:5000`. Check `MEMORY_API_BASE` in `background.js` if you changed the port, then reload the extension. |
| Popup: *"No readable text found on this page"* | The page has no `document.body` text (e.g. a PDF viewer or browser-internal page). Try a normal web page. |
| Extension won't load | Make sure Developer mode is on and you selected the project **folder** (the one containing `manifest.json`). Chromium-based browsers only. |
| Saved key returns 404 later | The server was restarted (storage is in-memory) or the key was deleted. See [Limitations](#security--limitations). |
| Graph page shows "0 memories" | Nothing stored yet (in-memory storage starts empty), or you're looking at a freshly restarted container. Save something via the API/extension, then hit **Refresh**. |
| A model's column/tab is missing | Columns and tabs come from key prefixes: a key like `claude/session-1` creates the `claude` column and tab (top-level keys land in **Ungrouped**). The page polls every 10s; **Refresh** forces an update. |
| CLI: *"could not reach HiveMind"* | Server isn't running, or `HIVEMIND_URL`/`--base-url` points elsewhere. Start it with `docker compose up --build` or `python3 run_server.py`. |

## Roadmap

Ideas, in rough priority order:

- [x] Terminal CLI (`hivemind.py`)
- [x] Web GUI — Chats by model, Graph and Stats pages at `/`
- [ ] Persistence (SQLite or a JSON file) so memory survives restarts
- [ ] Optional token authentication for the API
- [ ] Append/log mode per key instead of overwrite-only snapshots
- [ ] Smarter extraction for specific chat UIs (per-message records)
- [ ] Search / semantic recall (embeddings) instead of exact-key lookup
- [ ] Production WSGI server (`gunicorn`) in the Docker image

## License

MIT — see [LICENSE](LICENSE).
