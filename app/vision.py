"""Reads a nutrition label, or estimates a meal, from a photo: one call to the Claude API per photo.

Switched on by an API key. (For a model of your own, see local_vision.py.) Settings (environment):
  ANTHROPIC_API_KEY    a key from https://platform.claude.com, for one workspace; no key, no photos
  VISION_MODEL         default claude-opus-5-6; claude-haiku-5-5 is much cheaper. Any Claude model
                       with image input and structured outputs works
  VISION_EFFORT        default medium: low, medium, high... how much Claude thinks first; none =
                       leave it out, for older models that don't have it (claude-haiku-4-5)
  ANTHROPIC_BASE_URL   default https://api.anthropic.com; for tests or a gateway of your own

This is plain HTTP rather than Anthropic's SDK, because kcal has no dependencies. Nothing here
retries: the SDK would, but a person is waiting and every call costs money, so the page says what
went wrong and they decide. Photos aren't stored, and neither they nor what the user wrote is
logged; the log gets one line per photo with its size, time and tokens, or what went wrong.

To try a key on one JPEG:  python3 app/vision.py label photo.jpg   (or: meal photo.jpg)
"""
import base64
import binascii
import http.client
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
MODEL = os.environ.get("VISION_MODEL", "").strip() or "claude-opus-5-6"
EFFORT = os.environ.get("VISION_EFFORT", "").strip().lower() or "medium"
BASE_URL = (os.environ.get("ANTHROPIC_BASE_URL", "").strip() or "https://api.anthropic.com").rstrip("/")
API_VERSION = "2026-10-21"
TIMEOUT = 120
# Room for the thinking, which counts too, and then the answer (a few hundred tokens).
MAX_TOKENS = 16000
MAX_IMAGE = 5 * 1024 * 1024
RUNS = threading.BoundedSemaphore(2)  # photos read at the same time

NUM = {"type": "number"}
MACROS = {
    "type": "object", "additionalProperties": False,
    "required": ["kcal", "protein", "fat", "carbs"],
    "properties": {k: NUM for k in ("kcal", "protein", "fat", "carbs")},
}
KINDS = {
    "label": {
        "system": (
            "You read nutrition labels from photos for a calorie log. Give values per 100 g "
            "(or per 100 ml for drinks). Labels may be in any language and use decimal commas. "
            "If the label only gives values per serving, convert them with the serving size. "
            "Use the kcal figure; if there is only kJ, divide by 4.184. carbs = carbohydrate as "
            "printed. serving = grams or ml in one portion if the label says, else null. name = "
            "the product's name if the photo shows it, else an empty string. note = one short "
            "sentence, only if something needs checking (a conversion you made, a blurry digit), "
            "else an empty string. If the photo isn't a readable nutrition label, set readable "
            "to false."
        ),
        "prompt": "Read this nutrition label.",
        "schema": {
            "type": "object", "additionalProperties": False,
            "required": ["readable", "name", "unit", "per100", "serving", "note"],
            "properties": {
                "readable": {"type": "boolean"},
                "name": {"type": "string"},
                "unit": {"type": "string", "enum": ["g", "ml"]},
                "per100": MACROS,
                "serving": {"type": ["number", "null"]},
                "note": {"type": "string"},
            },
        },
    },
    "meal": {
        "system": (
            "You estimate the calories and macros of a meal from a photo, for a calorie log. "
            "Identify each component, estimate its weight as served in grams from visual cues "
            "(plate and cutlery size, depth, density), then give kcal, protein, fat and carbs per "
            "component from typical values, including hidden fats (oil, butter, sauces, cheese). "
            "Be realistic rather than optimistic; restaurant portions run large. The user may "
            "say what the dish is and add details: ingredients, how it was cooked, weights, "
            "portion size, how much of it they ate. Trust what they say over the photo: use a "
            "weight or count they give instead of your own guess, and include ingredients they "
            "mention even if you can't see them. If they ate only part of what the photo shows, "
            "give the items and total for the part they ate. total = the sum of the items. "
            "name = a short name for the meal. confidence = how well the photo shows the portion. "
            "assumptions = one short sentence on what most affects the estimate. If there is no "
            "food in the photo, set is_food to false."
        ),
        "prompt": "Estimate this meal.",
        "schema": {
            "type": "object", "additionalProperties": False,
            "required": ["is_food", "name", "items", "total", "confidence", "assumptions"],
            "properties": {
                "is_food": {"type": "boolean"},
                "name": {"type": "string"},
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object", "additionalProperties": False,
                        "required": ["name", "grams", "kcal", "protein", "fat", "carbs"],
                        "properties": {
                            "name": {"type": "string"}, "grams": NUM,
                            **{k: NUM for k in ("kcal", "protein", "fat", "carbs")},
                        },
                    },
                },
                "total": MACROS,
                "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
                "assumptions": {"type": "string"},
            },
        },
    },
}


class VisionError(Exception):
    """Why a photo couldn't be read, in words for the page; code = the HTTP status for it, detail =
    more for the log (an error's type and request id, which Anthropic's support asks for)."""

    def __init__(self, code, message, detail=""):
        super().__init__(message)
        self.code, self.detail = code, detail


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would follow a redirect with all the headers, handing the API key to another address.
    None makes it raise the redirect as an HTTPError instead."""

    def redirect_request(self, *args):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def log(line):
    print(line, file=sys.stderr, flush=True)


def ask(kind, image, hint="", details=""):
    """The answer for one photo (a base64 JPEG), a dict in the form of the kind's schema, or
    VisionError. hint = what the user calls the food; details = what else they say about a meal."""
    if not (KEY.isascii() and KEY.isprintable() and " " not in KEY):
        # http.client would refuse it with an error that quotes the key
        raise VisionError(502, "ANTHROPIC_API_KEY has characters no key has; copy it again")
    size = image_size(image)
    if not RUNS.acquire(timeout=TIMEOUT):
        raise VisionError(503, "other photos are still being read; try again in a minute")
    started, outcome = time.monotonic(), "failed"
    try:
        reply = send(request_body(kind, image, hint, details))
        used = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
        outcome = (f"{reply.get('stop_reason')}, {used.get('input_tokens')} tokens in, "
                   f"{used.get('output_tokens')} out")
        return read_reply(reply)
    except VisionError as e:
        outcome += f": {e}" + (f" ({e.detail})" if e.detail else "")
        raise
    finally:
        RUNS.release()
        log(f"photo ({kind}, {size // 1024} KB, {MODEL}): {time.monotonic() - started:.1f} s, {outcome}")


def image_size(image):
    """The bytes in a base64 image, or VisionError."""
    try:
        size = len(base64.b64decode(image, validate=True))
    except (binascii.Error, ValueError):
        raise VisionError(400, "the image is not valid base64") from None
    if not 0 < size <= MAX_IMAGE:
        raise VisionError(400, "the image is empty or too large")
    return size


def user_text(kind, hint, details):
    text = KINDS[kind]["prompt"]
    if hint:
        text += f"\nThe user describes it as: {hint}"
    if details:
        text += f"\nThe user adds: {details}"
    return text


def request_body(kind, image, hint, details):
    spec = KINDS[kind]
    return {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "system": spec["system"],
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image}},
            {"type": "text", "text": user_text(kind, hint, details)},
        ]}],
        "output_config": {
            "format": {"type": "json_schema", "schema": spec["schema"]},
            **({} if EFFORT == "none" else {"effort": EFFORT}),
        },
    }


def send(body):
    """POST to the Messages API; the reply's JSON object, or VisionError."""
    host = urlsplit(BASE_URL).hostname or "the Claude API"
    strange = VisionError(502, f"{host} sent something that isn't a Claude answer")
    try:
        request = urllib.request.Request(
            f"{BASE_URL}/v1/messages", method="POST", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "anthropic-version": API_VERSION,
                     "x-api-key": KEY},
        )
        with OPENER.open(request, timeout=TIMEOUT) as r:
            reply = json.loads(r.read(1_000_000))
    except urllib.error.HTTPError as e:
        raise api_error(e, host) from None
    except urllib.error.URLError as e:  # connecting failed; a slow answer is a TimeoutError
        raise VisionError(503, f"the kcal server can't reach {host}; check its internet connection",
                          redact(str(e.reason))) from None
    except TimeoutError:
        raise VisionError(504, "Claude took too long to answer; try again") from None
    except OSError:
        raise VisionError(503, f"the connection to {host} broke; try again") from None
    except (ValueError, RecursionError, http.client.HTTPException):  # not JSON, not HTTP, or not a web address
        raise strange from None
    if not isinstance(reply, dict):
        raise strange
    return reply


def api_error(e, host):
    """The VisionError for an error answer (an HTTPError). Goes by the status and error code:
    Anthropic may reword its messages, so those are only passed on."""
    try:
        with e:
            answer = json.loads(e.read(100_000))
        kind, message = str(answer["error"]["type"]), str(answer["error"]["message"])
        why = (answer["error"].get("details") or {}).get("error_code")
        request_id = answer.get("request_id")
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError,
            http.client.HTTPException):
        kind, message, why, request_id = "", "", None, None  # not Anthropic's: a proxy's error page, say
    code = 502
    if 300 <= e.code < 400:
        text = (f"{host} redirects elsewhere, and kcal won't send your API key along; "
                "check ANTHROPIC_BASE_URL")
    elif e.code == 401:
        text = "Anthropic didn't accept the API key; check ANTHROPIC_API_KEY"
    elif e.code == 402:
        text = ("the Anthropic account is out of credit or has a billing problem; "
                "see Billing at platform.claude.com")
    elif e.code == 404 and kind == "not_found_error":
        text = f"Anthropic has no model {MODEL} for this API key; check VISION_MODEL"
    elif e.code == 413:
        code, text = 400, "the image is too large"
    elif e.code == 429 and why == "enforced_spend_limit_reached":
        text = ("the Anthropic account reached its monthly spend limit; "
                "see Spend limits at platform.claude.com")
    elif e.code == 429:
        code, text = 503, "too many requests to Claude right now; try again in a minute"
    elif e.code == 529:
        code, text = 503, "Claude is overloaded right now; try again in a minute"
    elif e.code == 504 or kind == "timeout_error":
        code, text = 504, "Claude took too long to answer; try again"
    elif e.code >= 500:
        text = f"Anthropic had a problem (error {e.code}); try again in a minute"
    elif message:
        # Mostly 400, which is also how an empty credit balance, a spend limit of your own and a
        # setting the model doesn't take come back. Anthropic's message says which, and what to do.
        text = "Anthropic said: " + redact(" ".join(message.split()))[:300].rstrip(".")
    else:
        text = f"{host} answered with error {e.code}"
    return VisionError(code, text, redact(" ".join(str(x) for x in (e.code, kind, why, request_id) if x)))


def redact(text):
    return text.replace(KEY, "[API key]") if KEY else text


def read_reply(reply):
    """The JSON in a finished reply. The schema only holds when Claude stopped by itself."""
    stop = reply.get("stop_reason")
    if stop == "refusal":
        raise VisionError(502, "Claude declined to read this photo; try another one")
    if stop == "max_tokens":
        raise VisionError(502, "Claude ran out of room before answering; try again, or lower VISION_EFFORT")
    if stop == "end_turn":
        # Thinking blocks can come first, so go by type, and the JSON is in the last text block.
        blocks = reply.get("content") if isinstance(reply.get("content"), list) else []
        texts = [b.get("text") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
        try:
            answer = json.loads(texts[-1])
        except (IndexError, TypeError, ValueError, RecursionError):
            answer = None
        if isinstance(answer, dict):
            return answer
    # schema_enforcement_failed, or a stop reason this doesn't know
    raise VisionError(502, "Claude's answer wasn't usable; try again")


def main(args, ask=ask, problem="" if KEY else "set ANTHROPIC_API_KEY first"):
    if len(args) != 2 or args[0] not in KINDS:
        return f"usage: python3 {os.path.basename(sys.argv[0])} label|meal photo.jpg"
    if problem:
        return problem
    with open(args[1], "rb") as f:
        image = base64.b64encode(f.read()).decode()
    try:
        print(json.dumps(ask(args[0], image), indent=2, ensure_ascii=False))
    except VisionError as e:
        return f"couldn't read the photo: {e}"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
