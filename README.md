<p align="center">
  <img src="docs/logo.svg" width="128" alt="Engram logo" />
</p>

<h1 align="center">Engram</h1>

<p align="center">
  <em>Named after the neuroscience term for a physical memory trace.</em>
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
gone from the model's point of view. Engram gives them somewhere
to put things — and, just as importantly, gives *you* one shared place where
several models/agents can read and write the same memory.

It has three parts:

| Part | File(s) | Role |
| --- | --- | --- |
| **API server** | `run_server.py` | Flask HTTP API that stores JSON values under keys |
| **Web GUI** | `templates/index.html` | Obsidian-style graph with per-model tabs and search, served at `/` |
| **Browser extension** | `manifest.json`, `popup.html`, `popup.js`, `background.js` | "Engram" — saves the readable text of the current tab (e.g. a chat with a cloud model) to the API |

Anything that can speak HTTP — a local LLM, a cloud agent, a script, the
extension — can use the same API, so multiple models/agents can share one
memory by using different key prefixes (for example `agent-a/...`,
`agent-b/...`).

## How it works

```mermaid
flowchart LR
    subgraph Browser
        U["You, chatting with a<br/>cloud model in a tab"]
        P["Engram popup<br/>(popup.js)"]
        B["Background worker<br/>(background.js)"]
        U -->|"click extension,<br/>hit Save"| P
        P -->|"readable page text<br/>(document.body.innerText)"| B
    end

    subgraph Server["Engram server (Flask, port 5000)"]
        A["POST /memory/&lt;key&gt;"]
        S[("In-memory store<br/>key → JSON value")]
        A --> S
    end

    B -->|"POST http://127.0.0.1:5000/memory/&lt;key&gt;"| A

    L["Local LLM / cloud agent / script"] -->|"GET /memory/&lt;key&gt;"| S
    L -->|"POST /memory/&lt;key&gt;"| S
```

### 1. Recording a cloud chat (extension → server)

1. You open a chat with a cloud model and click the **Engram**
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
  "source": "engram-extension"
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

## Web GUI — memory graph

<http://localhost:5000> serves a graph view of everything in memory,
modelled on Obsidian's graph panel: each memory is a dot, and dots that are
related are joined by lines. The layout is a small physics simulation
running in the page (nodes repel each other, links act as springs, with a
weak pull toward the centre), so the graph settles on its own and can be
rearranged by hand.

![Memory graph GUI](docs/graph.png)

- **Nodes** are memory keys (light dots) and namespace folders (slate dots,
  e.g. `chatgpt` for everything under `chatgpt/`). Bigger dots have more links.
- **Links** come from shared namespaces (`chatgpt/session-1` →
  `chatgpt`) and from mentions: if an entry's text mentions another key —
  in full (`chatgpt/session-1`) or by its leaf name as a whole word
  (`session-2`) — the two are joined. This is the same data returned by
  `GET /graph`.
- **Drag** a node to rearrange it (its neighbours spring along), drag the
  background to pan, scroll to zoom, double-click (or **Reset view**) to
  fit the whole graph again.
- **Hover** a node to light up it and everything it links to. **Click** it
  to open a side panel with the entry's text/metadata, its links
  (clickable — they jump to that node, switching model tab if needed), and
  a delete button for memories.
- **Model tabs:** the vertical tab bar on the left holds one tab per
  model/agent — every top-level key prefix (`chatgpt`, `agent-a`,
  `claude`, …) plus **All memories** and **Ungrouped** for keys with no
  prefix. A tab scopes the graph to that model's long-term memory:
  its own entries and folder are full-strength, while memories from other
  models that link into it stay visible as dimmed "ghost" nodes. Tabs are
  derived from the data (`GET /graph` returns per-namespace counts), so
  the more models you connect, the more tabs appear — save a
  `claude/session-1` key and a Claude tab shows up on its own (the page
  polls for new data every 10 seconds; **Refresh** forces it).
- **Two searches:** the top bar searches *everything* — keys, labels and
  entry text — with a results dropdown (arrow keys + Enter work;
  picking a result jumps to that memory's tab and opens it). Each tab
  also has its own search box in the toolbar above the graph, which
  filters/highlights only that model's graph as you type (Enter jumps to
  the first match). Press `/` anywhere to focus the global search.

The GUI is a single self-contained page (`templates/index.html`, vanilla
JS/canvas, no CDN or build step), so it works offline inside the Docker
image exactly as it does locally.

## Quick start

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
<http://localhost:5000> in a browser for the memory graph.

### Option B — plain Python

Requires Python 3.9+ (3.12 recommended):

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run_server.py
```

The server listens on `http://127.0.0.1:5000` (all interfaces, port 5000).
Set the `PORT` environment variable to change the port, e.g.
`PORT=8080 python run_server.py`.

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
5. Pin **Engram** to the toolbar.
6. Open any page — for example a chat with a cloud model — click the
   extension button, optionally name the memory key, and click
   **Save page to memory**. The popup confirms with
   `Saved under key "<key>".`

If the popup says it could not reach the server, the API is probably not
running (or is on a different port — the extension expects
`http://127.0.0.1:5000`; change `MEMORY_API_BASE` in `background.js` and
reload the extension in `chrome://extensions` if yours differs).

## API reference

Base URL: `http://127.0.0.1:5000`

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Web GUI — the memory graph (see [Web GUI](#web-gui--memory-graph)) |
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
engram/
├── run_server.py        # Flask API (key/value memory store)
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
│   └── index.html       # Web GUI: memory graph with model tabs (canvas physics)
├── docs/
│   ├── logo.svg         # Logo (mark used in this README and the GUI header)
│   ├── logo.png         # Logo, 512px PNG render
│   └── graph.png        # Screenshot used in this README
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
| A model's tab is missing | Tabs come from key prefixes: a key like `claude/session-1` creates the `claude` tab (top-level keys land in **Ungrouped**). The page polls every 10s; **Refresh** forces an update. |

## Roadmap

Ideas, in rough priority order:

- [x] Web GUI — Obsidian-style memory graph at `/`
- [ ] Persistence (SQLite or a JSON file) so memory survives restarts
- [ ] Optional token authentication for the API
- [ ] Append/log mode per key instead of overwrite-only snapshots
- [ ] Smarter extraction for specific chat UIs (per-message records)
- [ ] Search / semantic recall (embeddings) instead of exact-key lookup
- [ ] Production WSGI server (`gunicorn`) in the Docker image

## License

MIT — see [LICENSE](LICENSE).
