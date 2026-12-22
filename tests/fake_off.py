"""A stand-in for Open Food Facts' product API, so tests never touch the internet. The
products are made up.

API tests import it; for the UI test run it on its own:  python3 tests/fake_off.py 8098
and start the throwaway kcal with OFF_URL=http://127.0.0.1:8098/api/v2/product/{code}
"""
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


def ean(first12):
    """first12 plus its EAN-13 check digit."""
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(first12))
    return first12 + str((10 - total % 10) % 10)


JELLIES = ean("477000000008")
GIRA = ean("477000000001")     # a drink with energy in kJ only, sold in ml
NAME_ONLY = ean("477000000002")
GARBAGE = ean("477000000003")  # nonsense values: OFF has those too
BROKEN = ean("477000000004")   # OFF answers 500
UNKNOWN = ean("477000000005")  # OFF answers 404

PRODUCTS = {
    JELLIES: {
        "product_name": "Fruit jellies", "product_name_uk": "Фруктове желе", "brands": "Testini,Testini Foods", "quantity": "200 g",
        "nutriments": {"energy-kcal_100g": 310, "proteins_100g": 0, "fat_100g": 0.3,
                       "carbohydrates_100g": 76.5},
    },
    GIRA: {
        "product_name": "", "product_name_lt": "Duonos gira", "product_name_en": "Bread kvass",
        "brands": "Testini Drinks",
        "quantity": "0,5 l", "serving_quantity": "330",
        "nutriments": {"energy_100g": 150, "proteins_100g": "0,1", "carbohydrates_100g": 8.5},
    },
    NAME_ONLY: {"product_name": "Riešutų batonėlis", "brands": "Testini Bars", "nutriments": {}},
    GARBAGE: {"product_name": "Typo", "nutriments": {"energy-kcal_100g": 4800}},
}

hits = []  # codes asked for, in order


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        m = re.fullmatch(r"/api/v2/product/(\d+)(\?.*)?", self.path)
        code = m[1] if m else ""
        hits.append(code)
        if code == BROKEN:
            return self.reply(500, {"status": "failure"})
        if code not in PRODUCTS:
            return self.reply(404, {"status": 0, "status_verbose": "product not found"})
        # like OFF, only the fields asked for: a name kcal forgets to ask for stays unknown
        fields = parse_qs(urlsplit(self.path).query)["fields"][0].split(",")
        product = {k: v for k, v in PRODUCTS[code].items() if k in fields}
        self.reply(200, {"code": code, "status": 1, "product": product})

    def reply(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def start(port=0):
    """Serve in a background thread; returns (server, OFF_URL for kcal)."""
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}/api/v2/product/{{code}}"


if __name__ == "__main__":
    httpd, url = start(int(sys.argv[1]) if len(sys.argv) > 1 else 8098)
    print(f"fake Open Food Facts: OFF_URL={url}", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
