"""Reads photos with an AI model of your own instead of Claude: one call per photo to a server that
speaks OpenAI's chat completions, such as Ollama or llama.cpp.

Switched on by the server's address. Settings (environment):
  LOCAL_VISION_URL   the server, such as http://ollama:11434; /v1 is added if it has no path
  VISION_MODEL       the model's name there, such as qwen3.5:9b. It must be able to see images, and
                     there is no default
  VISION_EFFORT      default none: the model answers without thinking first. low, medium or high
                     let it think, which takes longer and needs more context than Ollama's 4096

The prompts and the form of the answer are Claude's (vision.KINDS). How well a model reads differs
a lot, and nothing here can tell: try it on photos whose numbers you know. For one JPEG:
  python3 app/local_vision.py label photo.jpg   (or: meal photo.jpg)
"""
import http.client
import json
import os
import re
import sys
import threading
import time
from urllib.parse import urlsplit

import vision
from vision import VisionError


def full_address(text):
    text = text.strip().rstrip("/")
    return f"{text}/v1" if re.fullmatch(r"https?://[^/]+", text) else text


URL = full_address(os.environ.get("LOCAL_VISION_URL", ""))
MODEL = os.environ.get("VISION_MODEL", "").strip()
EFFORT = os.environ.get("VISION_EFFORT", "").strip().lower() or "none"
CONNECT_TIMEOUT = 10  # a computer that is switched off doesn't answer at all
TIMEOUT = 170  # for everything; the README's nginx example gives up after 180
RUNS = threading.BoundedSemaphore(1)  # one photo at a time: two would share the same graphics card


def problem():
    """Why the settings can't work, in one sentence, or None."""
    try:
        parts = urlsplit(URL)
        ok = re.fullmatch(r"https?://[!-~]+", URL) and parts.hostname and parts.port != 0
    except ValueError:
        ok = False
    if not ok or "@" in parts.netloc or parts.query or parts.fragment:
        return "LOCAL_VISION_URL must be an address like http://ollama:11434"
    if not MODEL:
        return ("LOCAL_VISION_URL needs VISION_MODEL too, the name of a model on that server, such "
                "as qwen3.5:9b")
    return None


def ask(kind, image, hint="", details=""):
    """Like vision.ask: the answer for one photo (a base64 JPEG), or VisionError."""
    size = vision.image_size(image)
    started, outcome = time.monotonic(), "failed"
    if not RUNS.acquire(timeout=TIMEOUT):
        raise VisionError(503, "other photos are still being read; try again in a minute")
    try:
        left = TIMEOUT - (time.monotonic() - started)
        reply = send(request_body(kind, image, hint, details), max(0.1, left))
        used = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
        outcome = f"{used.get('prompt_tokens')} tokens in, {used.get('completion_tokens')} out"
        return read_reply(kind, reply)
    except VisionError as e:
        outcome += f": {e}" + (f" ({e.detail})" if e.detail else "")
        raise
    finally:
        RUNS.release()
        took = time.monotonic() - started
        vision.log(f"photo ({kind}, {size // 1024} KB, {MODEL}): {took:.1f} s, {outcome}")


def request_body(kind, image, hint, details):
    spec = vision.KINDS[kind]
    return {
        "model": MODEL,
        # An answer has a few hundred tokens. A small model can get stuck and repeat itself, so
        # there is little room for more, unless it thinks first.
        "max_tokens": 2000 if EFFORT == "none" else 16000,
        "temperature": 0,  # the same photo gives the same numbers
        "reasoning_effort": EFFORT,
        "stream": False,
        "messages": [
            {"role": "system", "content": spec["system"]},
            {"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image}"}},
                {"type": "text", "text": vision.user_text(kind, hint, details)},
            ]},
        ],
        "response_format": {"type": "json_schema", "json_schema": {
            "name": kind, "strict": True, "schema": spec["schema"]}},
    }


def send(body, timeout):
    """POST to the server; the reply's JSON object, or VisionError. Not with urllib, which has one
    time limit for connecting and answering, and would go through a proxy meant for the internet."""
    parts = urlsplit(URL)
    kind, port = ((http.client.HTTPSConnection, 443) if parts.scheme == "https" else
                  (http.client.HTTPConnection, 80))
    conn = kind(parts.hostname, parts.port or port, timeout=CONNECT_TIMEOUT)
    try:
        try:
            conn.connect()
        except (OSError, UnicodeError) as e:  # UnicodeError: a name no computer can have
            raise VisionError(503, "kcal can't reach the server at LOCAL_VISION_URL; check that it "
                              "is running and that the address is right", str(e)) from None
        conn.sock.settimeout(timeout)
        conn.request("POST", f"{parts.path}/chat/completions", json.dumps(body).encode(),
                     {"Content-Type": "application/json"})
        r = conn.getresponse()
        status, data = r.status, r.read(1_000_000)
    except TimeoutError:
        raise VisionError(504, f"{MODEL} took too long to answer; try again, or use a smaller "
                          "model") from None
    except (OSError, http.client.HTTPException) as e:
        raise VisionError(502, "the server at LOCAL_VISION_URL broke off; its log may say why",
                          str(e)) from None
    finally:
        conn.close()
    try:
        reply = json.loads(data)
    except (ValueError, RecursionError):
        reply = None
    if status != 200:
        raise api_error(status, reply)
    if not isinstance(reply, dict):
        raise VisionError(502, "the server at LOCAL_VISION_URL sent something that isn't an "
                          "answer; check the address")
    return reply


def api_error(status, reply):
    """The VisionError for an error answer. Servers word their messages differently, so those are
    only passed on."""
    error = reply.get("error") if isinstance(reply, dict) else None
    message = error.get("message") if isinstance(error, dict) else error
    message = " ".join(message.split())[:300].rstrip(".") if isinstance(message, str) else ""
    code = status if status in (503, 504) else 502
    if status == 404 and "model" in message.lower():
        text = (f"the server at LOCAL_VISION_URL has no model {MODEL}; download it there, or check "
                "VISION_MODEL")
    elif status == 404 or 300 <= status < 400:
        text = "there is no model server at this address; check LOCAL_VISION_URL"
    elif message:
        text = f"the server at LOCAL_VISION_URL said: {message}"
    else:
        text = f"the server at LOCAL_VISION_URL answered with error {status}"
    return VisionError(code, text, f"{status} {message}".strip())


def read_reply(kind, reply):
    """The JSON in a reply. Not every server holds a model to the schema, so look at what came."""
    try:
        choice = reply["choices"][0]
        text, finish = choice["message"]["content"], choice.get("finish_reason")
    except (LookupError, TypeError, AttributeError):
        text = finish = None
    if finish == "length":
        raise VisionError(502, f"{MODEL} ran out of room before it finished; try again, or use "
                          "another model")
    try:
        # some models put words or ``` around it
        answer = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except (AttributeError, TypeError, ValueError, RecursionError):
        answer = None
    needed = vision.KINDS[kind]["schema"]["required"]
    if not isinstance(answer, dict) or not all(key in answer for key in needed):
        raise VisionError(502, f"the answer from {MODEL} wasn't usable; try again, or use another "
                          "model")
    return answer


def doubt(per):
    """What to say about a label whose numbers don't fit together, or "". Fat has 9 kcal per gram,
    protein and carbs have 4. It finds some misread digits, not all of them; and fibre, alcohol and
    sweeteners shift the sum too, so it is only a hint."""
    total = 9 * per["fat"] + 4 * per["protein"] + 4 * per["carbs"]
    if abs(total - per["kcal"]) <= max(20, per["kcal"] / 5):
        return ""
    return "The calories don't match the protein, fat and carbs, so one of them may be misread."


if __name__ == "__main__":
    sys.exit(vision.main(sys.argv[1:], ask, problem() if URL else
                         "set LOCAL_VISION_URL and VISION_MODEL first"))
