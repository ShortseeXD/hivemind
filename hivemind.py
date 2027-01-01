#!/usr/bin/env python3
"""HiveMind CLI — terminal client for the HiveMind memory API.

No dependencies beyond the Python 3.9+ standard library. Talks to a
running HiveMind server over HTTP (default http://127.0.0.1:5000,
override with --base-url or the HIVEMIND_URL environment variable).

Examples:
    hivemind.py status
    hivemind.py list chatgpt
    hivemind.py search postgres
    hivemind.py show chatgpt/session-1
    hivemind.py add agent-a/todos --text "follow up tomorrow"
    echo "piped notes" | hivemind.py add inbox/quick --stdin
    hivemind.py stats
"""

import argparse
import json
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

DEFAULT_BASE = os.environ.get("HIVEMIND_URL", "http://127.0.0.1:5000").rstrip("/")


class ApiError(Exception):
    """The server could not be reached, or answered with an error."""


class CliError(Exception):
    """Bad input on our side (before any request is made)."""


class Client:
    def __init__(self, base_url):
        self.base = base_url.rstrip("/")

    def _call(self, method, path, payload=None, has_payload=False):
        data = json.dumps(payload).encode() if has_payload else None
        req = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = resp.read().decode("utf-8", "replace")
                return resp.status, json.loads(body) if body else None
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                parsed = json.loads(body) if body else None
            except json.JSONDecodeError:
                parsed = None
            detail = parsed.get("error") if isinstance(parsed, dict) else None
            raise ApiError(detail or f"server answered HTTP {e.code} for {method} {path}")
        except urllib.error.URLError as e:
            raise ApiError(
                f"could not reach HiveMind at {self.base} ({e.reason}).\n"
                "Is the server running? Start it with:\n"
                "    docker compose up --build      (or: python3 run_server.py)"
            )

    def get(self, path):
        return self._call("GET", path)[1]

    def post(self, path, value):
        return self._call("POST", path, value, has_payload=True)[1]

    def delete(self, path):
        return self._call("DELETE", path)[1]


# ------------------------------------------------------------------ helpers

def encode_key(key):
    key = key.strip().strip("/")
    if not key:
        raise CliError("memory key must not be empty")
    return "/".join(urllib.parse.quote(seg, safe="") for seg in key.split("/"))


def parse_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def fmt_date(value):
    dt = parse_dt(value)
    return dt.strftime("%d %b %Y") if dt else ""


def date_ts(node):
    dt = parse_dt(node.get("recordedAt", ""))
    return dt.timestamp() if dt else float("-inf")


def by_recent(nodes):
    return sorted(nodes, key=lambda n: (-date_ts(n), n["id"]))


def memories(graph):
    return [n for n in graph.get("nodes", []) if n.get("type") == "memory"]


def matches(node, q):
    return (
        q in node["id"].lower()
        or q in node.get("label", "").lower()
        or q in (node.get("preview") or "").lower()
    )


def snippet(node, q=""):
    preview = node.get("preview") or ""
    if not preview:
        return ""
    idx = preview.lower().find(q) if q else -1
    if idx < 0:
        text = preview
    else:
        start = max(0, idx - 35)
        end = min(len(preview), idx + 75)
        text = ("…" if start > 0 else "") + preview[start:end] + ("…" if end < len(preview) else "")
    width = max(40, shutil.get_terminal_size((100, 20)).columns - 4)
    return text if len(text) <= width else text[: width - 1] + "…"


def plural(n, word):
    form = word if n == 1 else (word[:-1] + "ies" if len(word) > 1 and word.endswith("y") and word[-2] not in "aeiou" else word + "s")
    return f"{n} {form}"


def fmt_bytes(n):
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def print_entries(entries, q=""):
    """Two-line-per-entry listing used by `list` and `search`."""
    for n in entries:
        date = fmt_date(n.get("recordedAt", ""))
        links = plural(n.get("degree", 0), "link") if n.get("degree") else ""
        meta = " · ".join(x for x in [date, links] if x)
        print(f"{n['id']:<52} {meta}")
        text = snippet(n, q)
        if text:
            print(f"    {text}")


def build_stats(graph):
    mems = memories(graph)
    counts = graph.get("counts", {})
    namespaces = counts.get("namespaces", [])
    named = [ns for ns in namespaces if ns["name"] != ""]
    ungrouped = [ns for ns in namespaces if ns["name"] == ""]
    ordered = sorted(named, key=lambda ns: (-ns["memories"], ns["name"])) + ungrouped

    by_model = []
    max_count = max([ns["memories"] for ns in ordered], default=1) or 1
    for ns in ordered:
        name = ns["name"] or "Ungrouped"
        own = [m for m in mems if m.get("namespace", "") == ns["name"]]
        own_ids = {m["id"] for m in own}
        group_ids = {
            n["id"] for n in graph.get("nodes", [])
            if n.get("type") == "group" and n.get("namespace", "") == ns["name"]
        }
        model_links = sum(
            1 for e in graph.get("edges", [])
            if e["source"] in own_ids or e["target"] in own_ids
            or e["source"] in group_ids or e["target"] in group_ids
        )
        stamps = [date_ts(m) for m in own if date_ts(m) != float("-inf")]
        by_model.append({
            "model": name,
            "chats": ns["memories"],
            "links": model_links,
            "latest": max(stamps) if stamps else None,
            "bar_pct": round(ns["memories"] / max_count * 100),
        })

    dated = [m for m in mems if date_ts(m) != float("-inf")]
    cutoff = datetime.now().astimezone() - timedelta(days=30)
    recent = sum(1 for m in dated if parse_dt(m["recordedAt"]) and parse_dt(m["recordedAt"]).astimezone() >= cutoff)
    mention_links = sum(1 for e in graph.get("edges", []) if e.get("kind") == "mention")
    via_extension = sum(1 for m in mems if "extension" in (m.get("source") or ""))

    return {
        "counts": counts,
        "totals": {
            "memories": len(mems),
            "models_connected": len(named),
            "links": len(graph.get("edges", [])),
            "stored_bytes": sum(m.get("size", 0) for m in mems),
        },
        "by_model": by_model,
        "activity": {
            "dated": len(dated),
            "undated": len(mems) - len(dated),
            "last_30_days": recent,
            "mention_links": mention_links,
            "namespace_links": len(graph.get("edges", [])) - mention_links,
            "via_extension": via_extension,
            "via_api_or_other": len(mems) - via_extension,
        },
        "most_connected": [
            {"id": m["id"], "label": m.get("label", ""), "links": m.get("degree", 0)}
            for m in sorted(mems, key=lambda m: (-m.get("degree", 0), m["id"]))[:5]
        ],
    }


# ------------------------------------------------------------------ commands

def cmd_status(client, args):
    health = client.get("/health")
    graph = client.get("/graph")
    counts = graph.get("counts", {})
    if args.json_output:
        print(json.dumps({"base_url": client.base, "health": health, "counts": counts}, indent=2))
        return 0
    print(f"HiveMind      {client.base}")
    print(f"Server        {health.get('status', '?')}")
    print(f"Memories      {counts.get('memories', 0)}")
    print(f"Models        {len(counts.get('namespaces', []))}")
    print(f"Links         {counts.get('links', 0)}")
    return 0


def cmd_models(client, args):
    graph = client.get("/graph")
    namespaces = graph.get("counts", {}).get("namespaces", [])
    if args.json_output:
        print(json.dumps(namespaces, indent=2))
        return 0
    named = sorted((n for n in namespaces if n["name"]), key=lambda n: (-n["memories"], n["name"]))
    ungrouped = [n for n in namespaces if not n["name"]]
    width = max([len(n["name"] or "Ungrouped") for n in namespaces], default=0)
    for ns in named + ungrouped:
        name = ns["name"] or "Ungrouped"
        print(f"{name:<{width}}  {plural(ns['memories'], 'chat')}")
    if not namespaces:
        print("No models yet — save a memory to create the first one.")
    return 0


def cmd_list(client, args):
    graph = client.get("/graph")
    entries = memories(graph)
    if args.model is not None:
        wanted = "" if args.model.lower() == "ungrouped" else args.model
        def in_model(n):
            if wanted == "":
                return "/" not in n["id"]
            return n["id"].startswith(wanted + "/") or n["id"] == wanted
        entries = [n for n in entries if in_model(n)]
    entries = by_recent(entries)
    if args.limit:
        entries = entries[: args.limit]
    if args.json_output:
        print(json.dumps(entries, indent=2))
        return 0
    if not entries:
        print("No memories found.")
        return 0
    print_entries(entries)
    return 0


def cmd_search(client, args):
    q = " ".join(args.query).lower()
    graph = client.get("/graph")
    scored = []
    for n in memories(graph):
        if n["id"].lower().startswith(q) or n.get("label", "").lower().startswith(q):
            score = 0
        elif matches(n, q):
            score = 1
        else:
            continue
        scored.append((score, n))
    scored.sort(key=lambda s: (s[0], s[1]["id"]))
    entries = [n for _, n in scored]
    if args.limit:
        entries = entries[: args.limit]
    if args.json_output:
        print(json.dumps(entries, indent=2))
        return 0
    if not entries:
        print(f"No matches for '{' '.join(args.query)}'.")
        return 0
    print_entries(entries, q)
    return 0


def cmd_show(client, args):
    value = client.get("/memory/" + encode_key(args.key))
    if args.json_output:
        print(json.dumps(value, indent=2))
        return 0
    if isinstance(value, dict) and isinstance(value.get("text"), str):
        print(value["text"])
        shown = {"text"}
        for field, label in [("title", "Title"), ("url", "URL"), ("recordedAt", "Saved"), ("source", "Via")]:
            if field in value:
                shown.add(field)
                print(f"\n{label}: {value[field]}")
        rest = {k: v for k, v in value.items() if k not in shown}
        if rest:
            print("\nData:")
            print(json.dumps(rest, indent=2))
    elif isinstance(value, str):
        print(value)
    else:
        print(json.dumps(value, indent=2))
    return 0


def cmd_add(client, args):
    if args.title or args.url:
        if args.json_value is not None:
            raise CliError("--title/--url need --text, --file or --stdin (or put them in the JSON yourself)")
    if args.json_value is not None:
        try:
            value = json.loads(args.json_value)
        except json.JSONDecodeError as e:
            raise CliError(f"--json is not valid JSON: {e}")
        if value is None:
            raise CliError("JSON value must not be null")
    else:
        if args.text is not None:
            content = args.text
        elif args.file:
            try:
                with open(args.file, encoding="utf-8") as fh:
                    content = fh.read()
            except OSError as e:
                raise CliError(f"could not read {args.file}: {e.strerror or e}")
        else:  # --stdin
            content = sys.stdin.read()
        if not content.strip():
            raise CliError("nothing to save: provide --text, --file or --stdin with content")
        value = {"text": content.rstrip("\n"), "source": "hivemind-cli"}
        if args.title:
            value["title"] = args.title
        if args.url:
            value["url"] = args.url
    result = client.post("/memory/" + encode_key(args.key), value)
    print(f"Saved {args.key} ({result.get('status', 'ok')})")
    return 0


def cmd_delete(client, args):
    if not args.yes:
        try:
            answer = input(f"Delete '{args.key}'? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            print("Cancelled.")
            return 0
    client.delete("/memory/" + encode_key(args.key))
    print(f"Deleted {args.key}")
    return 0


def cmd_stats(client, args):
    stats = build_stats(client.get("/graph"))
    if args.json_output:
        print(json.dumps(stats, indent=2))
        return 0
    t = stats["totals"]
    print(f"Memories           {t['memories']}")
    print(f"Models connected   {t['models_connected']}")
    print(f"Links              {t['links']}")
    print(f"Stored data        {fmt_bytes(t['stored_bytes'])}")
    print()
    print("By model")
    width = max([len(m["model"]) for m in stats["by_model"]], default=0)
    for m in stats["by_model"]:
        filled = round(m["bar_pct"] / 100 * 20)
        bar = "█" * filled + "░" * (20 - filled)
        latest = datetime.fromtimestamp(m["latest"]).strftime("%d %b %Y") if m["latest"] else "—"
        print(f"  {m['model']:<{width}}  {bar}  {plural(m['chats'], 'chat')} · {plural(m['links'], 'link')} · latest {latest}")
    print()
    print("Activity")
    a = stats["activity"]
    print(f"  Dated entries        {a['dated']} of {t['memories']}")
    print(f"  Saved in last 30d    {a['last_30_days']}")
    print(f"  Mention links        {a['mention_links']}")
    print(f"  Namespace links      {a['namespace_links']}")
    print(f"  Saved via extension  {a['via_extension']}")
    print(f"  Saved via API/other  {a['via_api_or_other']}")
    if stats["most_connected"]:
        print()
        print("Most connected")
        for m in stats["most_connected"]:
            print(f"  {m['label']:<24} {m['id']}  ({plural(m['links'], 'link')})")
    return 0


# ------------------------------------------------------------------ main

def build_parser():
    p = argparse.ArgumentParser(
        prog="hivemind",
        description="Terminal client for the HiveMind memory API (server: http://127.0.0.1:5000 by default).",
        epilog="Examples:\n"
               "  hivemind.py status\n"
               "  hivemind.py list chatgpt --limit 5\n"
               "  hivemind.py search postgres\n"
               "  hivemind.py show chatgpt/session-1\n"
               "  hivemind.py add agent-a/todos --text \"follow up tomorrow\"\n"
               "  echo notes | hivemind.py add inbox/quick --stdin\n"
               "  hivemind.py stats\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--base-url", default=DEFAULT_BASE,
                   help="HiveMind server URL (default: $HIVEMIND_URL or http://127.0.0.1:5000)")
    sub = p.add_subparsers(dest="command", required=True)

    def add_json_flag(sp):
        sp.add_argument("--json", dest="json_output", action="store_true", help="print raw JSON instead")

    sp = sub.add_parser("status", help="server health + totals")
    add_json_flag(sp); sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("models", help="list models/namespaces and their chat counts")
    add_json_flag(sp); sp.set_defaults(func=cmd_models)

    sp = sub.add_parser("list", help="list memories, most recent first (optionally one model)")
    sp.add_argument("model", nargs="?", help="only this model/namespace (e.g. chatgpt, or 'ungrouped')")
    sp.add_argument("--limit", type=int, default=0, help="maximum entries to show (0 = all)")
    add_json_flag(sp); sp.set_defaults(func=cmd_list)

    sp = sub.add_parser("search", help="search keys, labels and entry text across all models")
    sp.add_argument("query", nargs="+", help="search words")
    sp.add_argument("--limit", type=int, default=0, help="maximum results to show (0 = all)")
    add_json_flag(sp); sp.set_defaults(func=cmd_search)

    sp = sub.add_parser("show", help="print one memory (text + meta, or JSON)")
    sp.add_argument("key", help="memory key, e.g. chatgpt/session-1")
    add_json_flag(sp); sp.set_defaults(func=cmd_show)

    sp = sub.add_parser("add", help="save a memory under a key")
    sp.add_argument("key", help="memory key, e.g. agent-a/todos (new prefix = new model)")
    group = sp.add_mutually_exclusive_group(required=True)
    group.add_argument("--text", help="save this text")
    group.add_argument("--file", help="save the contents of a file")
    group.add_argument("--stdin", action="store_true", help="read the text from stdin")
    group.add_argument("--json", dest="json_value", metavar="JSON", help="save this JSON value")
    sp.add_argument("--title", help="title to store alongside --text/--file/--stdin")
    sp.add_argument("--url", help="URL to store alongside --text/--file/--stdin")
    sp.set_defaults(func=cmd_add)

    sp = sub.add_parser("delete", help="delete a memory (asks first unless --yes)")
    sp.add_argument("key", help="memory key, e.g. chatgpt/session-1")
    sp.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    sp.set_defaults(func=cmd_delete)

    sp = sub.add_parser("stats", help="totals, per-model breakdown, activity")
    add_json_flag(sp); sp.set_defaults(func=cmd_stats)

    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    client = Client(args.base_url)
    try:
        return args.func(client, args)
    except ApiError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except CliError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
