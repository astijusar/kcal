"""A stand-in for a photo service at VISION_URL (the format is described in app/server.py).

API tests import it and may set `answers[kind]` (a dict to return, or an int status code) before
a request; for the UI test run it on its own:  python3 tests/fake_vision.py 8094
and start the throwaway kcal with VISION_URL=http://127.0.0.1:8094
"""
import base64
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Made-up answers for a label and a meal.
LABEL = {"readable": True, "name": "Frozen pizza", "unit": "g",
         "per100": {"kcal": 250, "protein": 10.4, "fat": 9.1, "carbs": 31}, "serving": 300,
         "note": ""}
MEAL = {"is_food": True, "name": "Spaghetti bolognese with parmesan",
        "items": [
            {"name": "Spaghetti, cooked", "grams": 250, "kcal": 395, "protein": 14.5, "fat": 2.3, "carbs": 77},
            {"name": "Bolognese meat sauce", "grams": 150, "kcal": 190, "protein": 12, "fat": 11, "carbs": 9},
            {"name": "Grated parmesan", "grams": 30, "kcal": 118, "protein": 10, "fat": 8, "carbs": 1}],
        "total": {"kcal": 9999, "protein": 0, "fat": 0, "carbs": 0},  # kcal must add the items up itself
        "confidence": "medium", "assumptions": "The pasta under the cheese decides most of it."}

answers = {}  # kind -> dict or status code, for the next requests (API tests)
hits = []     # (kind, hint, details, image bytes)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        kind = self.path.strip("/")
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        hint, details = body.get("hint") or "", body.get("details") or ""
        hits.append((kind, hint, details, len(base64.b64decode(body.get("image") or ""))))
        answer = answers.get(kind, LABEL if kind == "label" else MEAL)
        if answer is MEAL and (hint or details):  # so the UI test can see what was sent
            answer = {**MEAL, "assumptions": f"{MEAL['assumptions']} (name: {hint or '-'}; details: {details or '-'})"}
        if hint == "fail":
            answer = 502
        if isinstance(answer, int):
            return self.reply(answer, {"error": "claude: something went wrong"})
        self.reply(200, answer)

    def reply(self, status, obj):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def start(port=0):
    """Serve in a background thread; returns (server, VISION_URL for kcal)."""
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


if __name__ == "__main__":
    httpd, url = start(int(sys.argv[1]) if len(sys.argv) > 1 else 8094)
    print(f"fake photo service: VISION_URL={url}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
