"""A stand-in for the Claude Messages API, so tests never use the internet or a real key.

It checks a request the way the real API does, as far as kcal uses it (headers, model, image block,
schema), and answers 400 when something is off, so a wrong request fails the test that sent it.
API tests import it and may set `script` (what the next requests get instead) or `answers[kind]`
(the JSON Claude writes); for the UI test run it on its own:  python3 tests/fake_claude.py 8094
and start the throwaway kcal with ANTHROPIC_API_KEY=sk-ant-fake ANTHROPIC_BASE_URL=http://127.0.0.1:8094
"""
import base64
import binascii
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fake_vision import LABEL, MEAL

KEY = "sk-ant-fake"
# Models it knows, and whether they take an effort.
MODELS = {"claude-opus-5-6": True, "claude-haiku-5-5": True, "claude-haiku-4-5": False}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
SCHEMA_WORDS = {"type", "properties", "required", "additionalProperties", "items", "enum"}

answers = {}  # kind -> the JSON to answer with
script = []   # for the next requests, in order: a dict of reply fields to change, or
              # (status, body, headers) sent as they are, or a number of seconds to hang first
hits = []     # {headers, body, kind} of every request that got past the checks
raw_hits = []  # (method, path, headers) of every request at all
busy = {"now": 0, "most": 0}  # requests hanging at once
lock = threading.Lock()


class Bad(Exception):
    def __init__(self, status, kind, message):
        super().__init__(message)
        self.status, self.kind = status, kind


def error(kind, message, code=None):
    """An error body as the API writes it."""
    details = {"details": {"error_code": code}} if code else {}
    return {"type": "error", "error": {"type": kind, "message": message, **details},
            "request_id": "req_fake123"}


def need(ok, message):
    if not ok:
        raise Bad(400, "invalid_request_error", message)


def check_schema(schema, where="schema"):
    """What structured outputs ask of a schema; every property required is kcal's own rule."""
    need(isinstance(schema, dict) and set(schema) <= SCHEMA_WORDS, f"{where}: unsupported keyword")
    if schema.get("type") == "object":
        need(schema.get("additionalProperties") is False, f"{where}: additionalProperties must be false")
        need(schema.get("required") == list(schema["properties"]), f"{where}: not every property is required")
        for name, sub in schema["properties"].items():
            check_schema(sub, f"{where}.{name}")
    if schema.get("type") == "array":
        check_schema(schema["items"], f"{where}[]")


def check(path, headers, body):
    """Raise Bad like the real API would; returns (kind, text)."""
    if path != "/v1/messages":
        raise Bad(404, "not_found_error", "Not Found")
    if headers.get("x-api-key") != KEY:
        raise Bad(401, "authentication_error", "invalid x-api-key")
    need(headers.get("anthropic-version") == "2026-10-21", "anthropic-version: not a valid version")
    need(headers.get("content-type") == "application/json", "content-type must be application/json")
    extra = set(body) - {"model", "max_tokens", "system", "messages", "output_config"}
    need(not extra, f"{', '.join(sorted(extra))}: Extra inputs are not permitted")
    model = body.get("model")
    if model not in MODELS:
        raise Bad(404, "not_found_error", f"model: {model}")
    need(isinstance(body.get("max_tokens"), int) and 1000 < body["max_tokens"] <= 64000, "max_tokens: bad value")
    need(isinstance(body.get("system"), str) and body["system"], "system: Field required")

    config = body.get("output_config") or {}
    need(set(config) <= {"format", "effort"}, "output_config: Extra inputs are not permitted")
    if "effort" in config:
        need(MODELS[model], "This model does not support the effort parameter.")
        need(config["effort"] in EFFORTS, f"output_config.effort: Input should be one of {', '.join(EFFORTS)}")
    need((config.get("format") or {}).get("type") == "json_schema", "output_config.format.type: Field required")
    schema = config["format"].get("schema")
    check_schema(schema)
    kind = "label" if "readable" in schema["properties"] else "meal"

    messages = body.get("messages")
    need(isinstance(messages, list) and len(messages) == 1 and messages[0].get("role") == "user",
         "messages: one user message expected")
    blocks = messages[0].get("content")
    need([b.get("type") for b in blocks] == ["image", "text"], "messages.0.content: an image, then text")
    source = blocks[0].get("source") or {}
    need(source.get("type") == "base64" and source.get("media_type") == "image/jpeg", "source: bad image source")
    try:
        need(base64.b64decode(source.get("data") or "", validate=True), "source.data: empty")
    except (binascii.Error, ValueError):
        raise Bad(400, "invalid_request_error", "source.data: not base64") from None
    return kind, blocks[1]["text"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):  # what a followed redirect would turn into
        raw_hits.append(("GET", self.path, dict(self.headers)))
        self.reply(200, {})

    def do_POST(self):
        headers = {k.lower(): v for k, v in self.headers.items()}
        raw_hits.append(("POST", self.path, headers))
        body = json.loads(self.rfile.read(int(headers.get("content-length") or 0)))
        with lock:
            step = script.pop(0) if script else {}
        try:
            self.answer(headers, body, step)
        except Bad as e:
            self.reply(e.status, error(e.kind, str(e)))

    def answer(self, headers, body, step):
        kind, said = check(self.path, headers, body)
        hits.append({"headers": headers, "body": body, "kind": kind})
        if isinstance(step, (int, float)):
            with lock:
                busy["now"] += 1
                busy["most"] = max(busy["most"], busy["now"])
            time.sleep(step)
            with lock:  # before the reply, which lets kcal send the next photo
                busy["now"] -= 1
            step = {}
        if isinstance(step, tuple):
            return self.reply(*step)
        hint = (re.search(r"^The user describes it as: (.*)$", said, re.M) or ["", ""])[1]
        details = (re.search(r"^The user adds: (.*)$", said, re.M) or ["", ""])[1]
        if hint == "fail":
            raise Bad(400, "invalid_request_error", "something went wrong")
        answer = answers.get(kind, LABEL if kind == "label" else MEAL)
        if answer is MEAL and (hint or details):  # so the UI test can see what was sent
            answer = {**MEAL, "assumptions": f"{MEAL['assumptions']} (name: {hint or '-'}; details: {details or '-'})"}
        self.reply(200, {
            "id": "msg_fake", "type": "message", "role": "assistant", "model": body["model"],
            "content": [{"type": "thinking", "thinking": "", "signature": "fake"},
                        {"type": "text", "text": json.dumps(answer)}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 3000, "output_tokens": 400}, **step,
        })

    def reply(self, status, obj, headers=None):
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        try:
            self.send_response(status)
            for k, v in {"Content-Type": "application/json", "Content-Length": str(len(data)),
                         **(headers or {})}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            pass  # kcal stopped waiting


def start(port=0):
    """Serve in a background thread; returns (server, ANTHROPIC_BASE_URL for kcal)."""
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


if __name__ == "__main__":
    httpd, url = start(int(sys.argv[1]) if len(sys.argv) > 1 else 8094)
    print(f"fake Claude API: ANTHROPIC_API_KEY={KEY} ANTHROPIC_BASE_URL={url}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
