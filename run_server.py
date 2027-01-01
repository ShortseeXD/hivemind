"""HiveMind API.

A tiny key/value memory service that LLMs, agents, and the companion
browser extension can read from and write to over HTTP.

Storage is intentionally simple: an in-memory ``dict`` mapping a key
(string) to any JSON value. Data does not survive a restart — see the
"Limitations" section in README.md.
"""

import json
import os
import re
from collections import Counter

from flask import Flask, Response, jsonify, render_template, request

app = Flask(__name__)

# key -> JSON value (dict, list, string, number, ...)
memory: dict[str, object] = {}

PORT = int(os.environ.get("PORT", "5000"))


@app.after_request
def add_cors_headers(response):
    """Allow browser extensions / web pages on other origins to call the API."""
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, DELETE, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


def json_response(value) -> Response:
    """Return any JSON value (object, array, scalar) as application/json."""
    return Response(json.dumps(value), mimetype="application/json")


def _iter_strings(value):
    """Yield every string contained in a stored JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_strings(item)


def _preview(value, limit=280) -> str:
    """One-line text preview of an entry, for graph search snippets."""
    if isinstance(value, dict) and isinstance(value.get("text"), str):
        text = value["text"]
    else:
        strings = list(_iter_strings(value))
        text = strings[0] if strings else json.dumps(value)
    return " ".join(text.split())[:limit]


def build_graph() -> dict:
    """Derive a link graph from the stored memories for the web GUI.

    Nodes are the memory keys themselves, plus one node per namespace
    prefix (``group:chatgpt`` for keys under ``chatgpt/``) so related
    keys cluster around their folder. Edges come from:

    - ``namespace``: a key and its parent namespace, or nested namespaces
    - ``mention``:   one entry's text mentions another key (or its leaf
      name) outright
    """
    nodes: dict[str, dict] = {}
    edges: dict[tuple[str, str], dict] = {}

    def add_node(node_id, node_type, label, parent=""):
        # The model/agent a node belongs to: first key segment. Top-level
        # keys (no slash) belong to the "" (ungrouped) namespace.
        stripped = node_id[len("group:"):] if node_id.startswith("group:") else node_id
        parts = stripped.split("/")
        namespace = "" if (node_type == "memory" and len(parts) == 1) else parts[0]
        return nodes.setdefault(
            node_id,
            {"id": node_id, "type": node_type, "label": label,
             "parent": parent, "degree": 0, "namespace": namespace,
             "preview": "", "recordedAt": "", "source": "", "size": 0},
        )

    def add_edge(a, b, kind, frm=None):
        if a == b:
            return
        pair = tuple(sorted((a, b)))
        if pair not in edges:  # first (strongest) kind wins
            edge = {"source": pair[0], "target": pair[1], "kind": kind}
            if frm:  # for mentions: which entry does the mentioning
                edge["from"] = frm
            edges[pair] = edge

    def ensure_group(prefix):
        """Create group nodes for every segment of ``a/b/c``; return the last."""
        parts = prefix.split("/")
        parent_id = ""
        group_id = ""
        for i, part in enumerate(parts):
            group_id = "group:" + "/".join(parts[: i + 1])
            add_node(group_id, "group", part, parent=parent_id)
            if parent_id:
                add_edge(parent_id, group_id, "namespace")
            parent_id = group_id
        return group_id

    for key in sorted(memory):
        label = key.rsplit("/", 1)[-1]
        parent_id = ""
        if "/" in key:
            parent_id = ensure_group(key.rsplit("/", 1)[0])
        node = add_node(key, "memory", label, parent=parent_id)
        node["preview"] = _preview(memory[key])
        node["size"] = len(json.dumps(memory[key]))
        if isinstance(memory[key], dict):
            if isinstance(memory[key].get("recordedAt"), str):
                node["recordedAt"] = memory[key]["recordedAt"]
            if isinstance(memory[key].get("source"), str):
                node["source"] = memory[key]["source"]
        if parent_id:
            add_edge(key, parent_id, "namespace")

    keys = sorted(memory)
    for key in keys:
        blob = "\n".join(_iter_strings(memory[key]))
        if not blob:
            continue
        lowered = blob.lower()
        for other in keys:
            if other == key:
                continue
            if other.lower() in lowered:
                add_edge(key, other, "mention", frm=key)
                continue
            leaf = other.rsplit("/", 1)[-1]
            # Leaf-name mentions are fuzzier, so require a whole word of
            # reasonable length to avoid linking on words like "todo".
            if len(leaf) >= 5 and re.search(r"\b" + re.escape(leaf) + r"\b", blob, re.I):
                add_edge(key, other, "mention", frm=key)

    for edge in edges.values():
        nodes[edge["source"]]["degree"] += 1
        nodes[edge["target"]]["degree"] += 1

    # Per-model counts drive the GUI's vertical tabs: one tab per
    # namespace present in memory ("" = ungrouped top-level keys). A new
    # model appears here automatically as soon as its first key is saved.
    namespaces = [
        {"name": name, "memories": count}
        for name, count in Counter(
            key.split("/", 1)[0] if "/" in key else "" for key in memory
        ).items()
    ]

    return {
        "nodes": list(nodes.values()),
        "edges": list(edges.values()),
        "counts": {
            "memories": len(memory),
            "groups": sum(1 for n in nodes.values() if n["type"] == "group"),
            "links": len(edges),
            "namespaces": namespaces,
        },
    }


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html")


@app.route("/api", methods=["GET"])
def api_info():
    return jsonify(
        service="hivemind",
        status="ok",
        endpoints={
            "graph_gui": "GET /",
            "graph_data": "GET /graph",
            "health": "GET /health",
            "list_keys": "GET /memory",
            "get_memory": "GET /memory/<key>",
            "save_memory": "POST /memory/<key>  (JSON body)",
            "delete_memory": "DELETE /memory/<key>",
        },
    )


@app.route("/graph", methods=["GET"])
def graph():
    return jsonify(build_graph())


@app.route("/health", methods=["GET"])
def health():
    return jsonify(status="ok")


@app.route("/memory", methods=["GET"])
def list_memory():
    return jsonify(keys=sorted(memory), count=len(memory))


@app.route("/memory/<path:key>", methods=["GET", "POST", "DELETE", "OPTIONS"])
def memory_key(key):
    if request.method == "OPTIONS":
        return jsonify(status="ok")

    if request.method == "GET":
        if key not in memory:
            return jsonify(error="key not found", key=key), 404
        return json_response(memory[key])

    if request.method == "POST":
        data = request.get_json(silent=True)
        if data is None:
            return jsonify(error="request body must be valid JSON"), 400
        memory[key] = data
        return jsonify(status="success", key=key), 201

    if request.method == "DELETE":
        if key not in memory:
            return jsonify(error="key not found", key=key), 404
        del memory[key]
        return jsonify(status="deleted", key=key)

    return jsonify(error="method not allowed"), 405


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, threaded=True)
