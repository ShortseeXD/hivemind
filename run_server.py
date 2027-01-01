"""Memory Storage App API.

A tiny key/value memory service that LLMs, agents, and the companion
browser extension can read from and write to over HTTP.

Storage is intentionally simple: an in-memory ``dict`` mapping a key
(string) to any JSON value. Data does not survive a restart — see the
"Limitations" section in README.md.
"""

import json
import os

from flask import Flask, Response, jsonify, request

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


@app.route("/", methods=["GET"])
def index():
    return jsonify(
        service="memory-storage-app",
        status="ok",
        endpoints={
            "health": "GET /health",
            "list_keys": "GET /memory",
            "get_memory": "GET /memory/<key>",
            "save_memory": "POST /memory/<key>  (JSON body)",
            "delete_memory": "DELETE /memory/<key>",
        },
    )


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
