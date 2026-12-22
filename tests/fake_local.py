"""A stand-in for Ollama's OpenAI-style API, so tests need no model.

It checks a request as far as kcal uses that API, and answers 400 when something is off. API tests
import it and may set `script` (what the next requests get instead) or `answers[kind]` (the text the
model writes); for the UI test run it on its own:  python3 tests/fake_local.py 8094
and start the throwaway kcal with LOCAL_VISION_URL=http://127.0.0.1:8094 VISION_MODEL=fake-vl:2b
"""
import base64
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fake_claude import check_schema
from fake_vision import LABEL, MEAL

MODEL = "fake-vl:2b"

answers = {}  # kind -> the text to answer with, or a dict to write as JSON
script = []   # for the next requests, in order: a dict of changes to the reply's choice, or
              # (status, body, headers) sent as they are, or a number of seconds to hang first
hits = []     # {headers, body, kind} of every request that got past the checks
raw_hits = []  # (method, path) of every request at all
busy = {"now": 0, "most": 0}  # requests hanging at once
lock = threading.Lock()


def error(message, kind="invalid_request_error"):
    """An error body as Ollama writes it."""
    return {"error": {"message": message, "type": kind, "param": None, "code": None}}


def check(body):
    """(kind, text) of a request; an AssertionError says what is wrong with it."""
    extra = set(body) - {"model", "max_tokens", "temperature", "reasoning_effort", "stream",
                         "messages", "response_format"}
    assert not extra, f"unknown fields: {extra}"
    assert body["stream"] is False, "stream must be off"
    assert body["reasoning_effort"] in ("none", "low", "medium", "high"), "bad reasoning_effort"
    system, user = body["messages"]
    assert system["role"] == "system" and system["content"], "no system prompt"
    image, text = user["content"]
    assert (user["role"], image["type"], text["type"]) == ("user", "image_url", "text"), "bad message"
    assert base64.b64decode(image["image_url"]["url"].removeprefix("data:image/jpeg;base64,"),
                            validate=True), "empty image"
    form = body["response_format"]
    assert form["type"] == "json_schema" and form["json_schema"]["strict"] is True, "bad format"
    check_schema(form["json_schema"]["schema"])
    return form["json_schema"]["name"], text["text"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):  # what a followed redirect would turn into
        raw_hits.append(("GET", self.path))
        self.reply(200, {})

    def do_POST(self):
        raw_hits.append(("POST", self.path))
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        with lock:
            step = script.pop(0) if script else {}
        if self.path != "/v1/chat/completions":
            return self.reply(404, b"404 page not found")
        if body.get("model") != MODEL:
            return self.reply(404, error(f'model "{body.get("model")}" not found', "not_found_error"))
        try:
            kind, said = check(body)
        except (AssertionError, LookupError, TypeError, ValueError) as e:
            return self.reply(400, error(f"{type(e).__name__}: {e}"))
        hits.append({"headers": dict(self.headers), "body": body, "kind": kind})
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
        answer = answers.get(kind, LABEL if kind == "label" else MEAL)
        hint = (re.search(r"^The user describes it as: (.*)$", said, re.M) or ["", "-"])[1]
        details = (re.search(r"^The user adds: (.*)$", said, re.M) or ["", "-"])[1]
        if answer is MEAL:  # so the UI test can see what was sent
            answer = {**MEAL, "assumptions": f"(name: {hint}; details: {details})"}
        self.reply(200, {
            "id": "chatcmpl-1", "object": "chat.completion", "model": MODEL,
            "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": answer if isinstance(answer, str) else json.dumps(answer)},
                **step}],
            "usage": {"prompt_tokens": 2100, "completion_tokens": 90, "total_tokens": 2190},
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
    """Serve in a background thread; returns (server, LOCAL_VISION_URL for kcal)."""
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


if __name__ == "__main__":
    httpd, url = start(int(sys.argv[1]) if len(sys.argv) > 1 else 8094)
    print(f"fake Ollama: LOCAL_VISION_URL={url} VISION_MODEL={MODEL}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
