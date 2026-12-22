"""What keeps strangers out, and kcal up when they try: network checks, connection limits, wrong
passwords, sessions, odd requests. Run with the others: `python3 -m unittest discover -s tests`."""
import contextlib
import http.client
import io
import ipaddress
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.pop("ANTHROPIC_API_KEY", None)  # yours, if you have one: tests never use it
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import server  # noqa: E402
import fake_off  # noqa: E402
import fake_vision  # noqa: E402

server.Handler.log_message = lambda *a, **k: None
PASSWORD = "correct horse battery"
HIDDEN = b"GET /healthz HTTP/1.1\r\nHost: localhost\r\n\r\n"  # a request inside another one's body


def statuses(answer):
    """The status of every response in raw bytes."""
    return [int(part[:3]) for part in answer.split(b"HTTP/1.1 ")[1:]]


class SecurityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.off, cls.off_url = fake_off.start()
        cls.vision, cls.vision_url = fake_vision.start()
        cls.httpd = server.Server(("::", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for httpd in (cls.httpd, cls.off, cls.vision):
            httpd.shutdown()
            httpd.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        self.set(DB_PATH=os.path.join(self.tmp.name, f"{self.id()}.db"), OFF_URL=self.off_url,
                 VISION_URL=self.vision_url, PASSWORD="", HOSTS=set())
        server.init_db()
        server.tries.clear()

    def set(self, **settings):
        """Change settings of the server for this test."""
        for name, value in settings.items():
            patch = mock.patch.object(server, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def req(self, method, path, body=None, headers=None, address="127.0.0.1"):
        conn = http.client.HTTPConnection(address, self.port, timeout=5)
        self.addCleanup(conn.close)
        conn.request(method, path, None if body is None else json.dumps(body), {
            "X-Kcal": "1", **({} if body is None else {"Content-Type": "application/json"}),
            **(headers or {})})
        r = conn.getresponse()
        data = r.read()
        if r.getheader("Content-Type", "").startswith("application/json"):
            data = json.loads(data)
        return r.status, data, r

    def connect(self, address="127.0.0.1", send=b""):
        s = socket.create_connection((address, self.port), timeout=5)
        self.addCleanup(s.close)
        s.sendall(send)
        return s

    def rest(self, s):
        """Everything until the server closes the connection."""
        out = b""
        with contextlib.suppress(ConnectionError):
            while chunk := s.recv(65536):
                out += chunk
        return out

    def raw(self, head, body=b""):
        return self.rest(self.connect(send="\r\n".join([*head, "", ""]).encode("latin-1") + body))

    def sign_in(self):
        status, _, r = self.req("POST", "/api/login", {"password": PASSWORD})
        self.assertEqual(status, 200)
        return {"Cookie": r.getheader("Set-Cookie").split(";")[0]}

    # --- without a password: only the home network, also behind a proxy --------------------

    def test_forwarded_addresses(self):
        def ask(*forwarded, host="127.0.0.1:8091"):
            lines = [f"X-Forwarded-For: {f}" for f in forwarded]
            return statuses(self.raw(["GET /api/day/2026-12-01 HTTP/1.1", f"Host: {host}",
                                      "Connection: close", *lines]))[0]

        for host in ["127.0.0.1:8091", "box.tail1234.ts.net", "kcal"]:  # names proxies send
            self.assertEqual(ask("203.0.113.9", host=host), 403, host)
            self.assertEqual(ask("192.168.1.20", host=host), 200, host)  # a proxy at home
            self.assertEqual(ask("100.101.102.103", host=host), 200, host)  # tailscale serve
        for ok in ["fd7a:115c:a1e0::5", "::ffff:10.0.0.9", "192.168.1.20:51234", "[fd00::1]:443",
                   "10.0.0.9, 172.17.0.1"]:
            self.assertEqual(ask(ok), 200, ok)
        for bad in ["2001:db8::1", "::ffff:203.0.113.9", "203.0.113.9:443", "[2001:db8::1]:443",
                    "10.0.0.9, 203.0.113.9", "203.0.113.9, 10.0.0.9", "10.0.0.9,", "", "unknown", "_x"]:
            self.assertEqual(ask(bad), 403, bad)
        # a proxy may add its own line, before or after one the client made up
        self.assertEqual(ask("10.0.0.9", "203.0.113.9"), 403)
        self.assertEqual(ask("203.0.113.9", "10.0.0.9"), 403)
        # nor can a line Python's parser stops at hide it
        self.assertEqual(ask("10.0.0.9\r\nX: a\r\r\nX-Forwarded-For: 203.0.113.9"), 431)
        self.assertEqual(ask("10.0.0.9\r\nbad line: x\r\nX-Forwarded-For: 203.0.113.9"), 400)

    def test_what_the_refusals_say(self):
        def page(**headers):
            status, text, _ = self.req("GET", "/", headers={
                k.replace("_", "-"): v for k, v in headers.items()})
            self.assertEqual(status, 403)
            return text.decode()

        text = page(X_Forwarded_For="203.0.113.9")
        self.assertIn("203.0.113.9", text)
        self.assertIn("Set KCAL_PASSWORD first", text)
        self.assertNotIn("<script", page(X_Forwarded_For="<script>alert(1)</script>"))
        self.assertIn("Set KCAL_PASSWORD first", page(Tailscale_Funnel_Request="?1",
                                                      X_Forwarded_For="100.101.102.103"))
        text = page(Host="kcal.example.com")
        self.assertLess(text.index("set KCAL_PASSWORD first"), text.index("ALLOW_HOSTS=kcal.example.com"))

        # with a password, a proxy can pass on anyone
        self.set(PASSWORD=PASSWORD)
        for headers in [{"X-Forwarded-For": "203.0.113.9"}, {"X-Forwarded-For": "unknown"},
                        {"Tailscale-Funnel-Request": "?1"}]:
            headers["Host"] = "kcal.example.com"
            self.assertEqual(self.req("GET", "/", headers=headers)[0], 200)
            self.assertEqual(self.req("GET", "/api/foods", headers=headers)[0], 401)
        # but the address that connects still has to be allowed
        self.set(ALLOW=[ipaddress.ip_network("10.0.0.0/8")])
        self.assertIn("ALLOW_NETS", page())
        self.assertNotIn("KCAL_PASSWORD", page())

    # --- connections ----------------------------------------------------------------------

    def test_outside_addresses(self):
        self.set(ALLOW=[ipaddress.ip_network("::1/128")], OUTSIDE_MAX=2, OUTSIDE_SECONDS=0.5)
        # a browser sees why, and nothing it sends is looked at
        for request in [b"GET / HTTP/1.1\r\nHost: x\r\n\r\n", b"\x00nonsense"]:
            answer = self.rest(self.connect(send=request))
            self.assertEqual(statuses(answer), [403])
            self.assertIn(b"kcal doesn't answer 127.0.0.1,", answer)
            self.assertIn(b"set KCAL_PASSWORD first", answer)
        # a few at a time, for a moment, and never in the way of the others
        started = time.monotonic()
        held = [self.connect() for _ in range(6)]
        self.assertEqual(self.req("GET", "/healthz", address="::1")[0], 200)
        self.assertLessEqual(len(self.httpd.open), 3)
        self.assertEqual([self.rest(s) for s in held], [b""] * 6)
        self.assertLess(time.monotonic() - started, 3)

    def test_connection_limit(self):
        self.set(OPEN_MAX=5)
        owner = http.client.HTTPConnection("::1", self.port, timeout=5)
        self.addCleanup(owner.close)

        def owner_asks():
            owner.request("GET", "/api/config")
            r = owner.getresponse()
            return r.status, bool(r.read()), owner.sock is not None

        self.assertEqual(owner_asks(), (200, True, True))
        mine = owner.sock
        # someone opens many: they push out their own, and not the owner's older idle connection
        held = [self.connect(send=b"G") for _ in range(20)]
        self.assertEqual(owner_asks(), (200, True, True))
        self.assertIs(owner.sock, mine)
        self.assertLessEqual(len(self.httpd.open), 5)
        self.assertEqual(self.rest(held[0]), b"")
        # behind a proxy or in Docker everyone has the same address: a new one still gets in
        for _ in range(3):
            self.assertEqual(self.req("GET", "/healthz")[0], 200)

    def test_requests_in_progress_stay(self):
        self.set(OPEN_MAX=3)
        go = threading.Event()
        self.addCleanup(go.set)
        self.set(photo=lambda body: go.wait(10) and {"read": True})
        got = []

        def read_photo():
            got.append(self.req("POST", "/api/photo", {"kind": "meal"})[:2])

        def busy():
            return sum(c.busy for c in list(self.httpd.open.values()))

        photos = [threading.Thread(target=read_photo) for _ in range(3)]
        for t in photos[:2]:
            t.start()
        until = time.monotonic() + 5
        while busy() < 2 and time.monotonic() < until:
            time.sleep(0.01)
        held = [self.connect(send=b"G") for _ in range(10)]
        self.assertEqual(busy(), 2)
        self.assertEqual(self.req("GET", "/healthz")[0], 200)  # one place left, and it's enough
        photos[2].start()
        while busy() < 3 and time.monotonic() < until:
            time.sleep(0.01)
        self.assertEqual(self.rest(self.connect()), b"")  # none left: closed at once, not kept waiting
        go.set()
        for t in photos:
            t.join(5)
        self.assertEqual(got, [(200, {"read": True})] * 3)
        self.assertEqual(self.rest(held[0]), b"")

    def test_who_can_hold_a_place(self):
        self.set(PASSWORD=PASSWORD, OPEN_MAX=3)
        me = self.sign_in()
        go = threading.Event()
        self.addCleanup(go.set)

        def busy():
            return sum(c.busy for c in list(self.httpd.open.values()))

        # signed out: requests that take long, however many, never keep others out
        self.set(login=lambda *a: go.wait(10) and [])
        login = b"POST /api/login HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}"
        held = [self.connect(send=login) for _ in range(6)]
        self.assertEqual(self.req("GET", "/healthz")[0], 200)
        self.assertEqual(busy(), 0)
        self.assertEqual(self.rest(held[0]), b"")

        # signed in: a slow upload isn't pushed out by them
        body = b'{"day": "2026-12-01", "kcal": 5}'
        upload = self.connect(send=(
            f"POST /api/entries HTTP/1.1\r\nHost: x\r\nCookie: {me['Cookie']}\r\nConnection: close\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n").encode() + body[:9])
        until = time.monotonic() + 5
        while not busy() and time.monotonic() < until:
            time.sleep(0.01)
        for _ in range(8):
            self.connect(send=login)
        self.assertEqual(self.req("GET", "/healthz")[0], 200)
        upload.sendall(body[9:])
        self.assertEqual(statuses(self.rest(upload)), [201])

    def test_slow_requests(self):
        def drip(start):
            """Seconds until the server gives up on a byte every 50 ms."""
            s, started = self.connect(send=start), time.monotonic()
            s.settimeout(0.05)
            while time.monotonic() - started < 4:
                try:
                    if s.send(b"a") and not s.recv(100):
                        break
                except TimeoutError:
                    continue
                except ConnectionError:
                    break
            return time.monotonic() - started

        self.set(HEAD_SECONDS=0.4, BODY_SECONDS=0.6)
        for start, seconds in [
            (b"G", 0.4), (b"GET / HTTP/1.1\r\nX: ", 0.4),
            (b"POST /api/login HTTP/1.1\r\nHost: localhost\r\nContent-Length: 9000\r\n\r\n", 0.6),
        ]:
            took = drip(start)
            self.assertGreater(took, seconds - 0.1, start)
            self.assertLess(took, seconds + 1, start)
        # an idle connection isn't a slow request: proxies keep theirs for later
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(conn.close)
        for _ in range(2):
            conn.request("GET", "/healthz")
            sock = conn.sock
            self.assertEqual(conn.getresponse().read(), b"ok\n")
            time.sleep(0.8)
            self.assertIs(conn.sock, sock)
        # until its own time is up
        self.set(IDLE_SECONDS=0.2)
        self.assertEqual(self.rest(self.connect()), b"")

    def test_header_size(self):
        def ask(lines, size):
            return statuses(self.raw(["GET /healthz HTTP/1.1", "Host: localhost", "Connection: close",
                                      *[f"X-{i}: {'a' * size}" for i in range(lines)]]))
        self.assertEqual(ask(5, 4000), [200])
        self.assertEqual(ask(1, 60_000), [431])
        self.assertEqual(ask(90, 1000), [431])

    # --- wrong passwords and sessions -------------------------------------------------------

    def test_guessing_from_one_ipv6_network(self):
        self.set(PASSWORD=PASSWORD)

        def guess(address, password="x"):
            return self.req("POST", "/api/login", {"password": password},
                            {"X-Forwarded-For": address})[0]

        got = [guess(f"2001:db8:0:1::{i:x}") for i in range(1, 30)]
        self.assertEqual(got, [401] * 5 + [429] * 24)
        self.assertEqual(guess("[2001:DB8:0:1:ffff::9]:443", PASSWORD), 429)  # however it's written
        self.assertEqual(guess("2001:db8:0:2::1", PASSWORD), 200)
        self.assertEqual(guess("198.51.100.7", PASSWORD), 200)
        self.assertEqual(server.one_client("::ffff:10.0.0.9"), server.one_client("10.0.0.9"))
        self.assertNotEqual(server.one_client("10.0.0.8"), server.one_client("10.0.0.9"))

    def test_sign_out_everywhere(self):
        self.set(PASSWORD=PASSWORD)
        phone, laptop = self.sign_in(), self.sign_in()

        def works(cookie):
            return self.req("GET", "/api/foods", headers=cookie)[0] == 200

        # plain signing out is for this browser only
        self.assertEqual(self.req("POST", "/api/logout", {}, phone)[0], 200)
        self.assertTrue(works(phone))
        # everywhere needs a session, or a stranger could do it
        self.assertEqual(self.req("POST", "/api/logout/everywhere", {})[0], 401)
        self.assertTrue(works(phone))
        status, data, r = self.req("POST", "/api/logout/everywhere", {}, laptop)
        self.assertEqual((status, data), (200, {"signed_in": False}))
        self.assertTrue(r.getheader("Set-Cookie").startswith(f"{laptop['Cookie'].split('=')[0]}=; Max-Age=0"))
        self.assertFalse(works(phone) or works(laptop))
        server.init_db()  # nor after a restart
        self.assertFalse(works(phone) or works(laptop))
        self.assertTrue(works(self.sign_in()))
        self.assertEqual(self.req("GET", "/api/logout/everywhere", headers=self.sign_in())[0], 405)

    def test_big_cookies(self):
        self.set(PASSWORD=PASSWORD)
        cookie = self.sign_in()["Cookie"]
        for size, status in [(7000, 200), (8200, 401)]:
            got = self.req("GET", "/api/foods", headers={"Cookie": f"{';' * size}{cookie}"})[0]
            self.assertEqual(got, status, size)

    # --- odd requests -----------------------------------------------------------------------

    def test_unread_bodies(self):
        # a request hidden in the body of another must never run
        self.set(PASSWORD=PASSWORD)
        post = ["POST /api/login HTTP/1.1", "Host: localhost", "Content-Type: application/json"]
        n = len(HIDDEN)
        for lengths in [["Content-Length: 0", f"Content-Length: {n}"], [f"Content-Length: {n}"] * 2,
                        [f"Content-Length: +{n}"], ["Content-Length: 4_1"], ["Content-Length: -1"],
                        [f"Content-Length: 0, {n}"], ["Content-Length:"], ["Content-Length: ²"],
                        [f"Content-Length : {n}"], ["bad line: x", f"Content-Length: {n}"]]:
            self.assertEqual(statuses(self.raw(post + lengths, HIDDEN)), [400], lengths)
        self.assertEqual(statuses(self.raw(post + ["Content-Length: 99999999"], HIDDEN)), [413])

        # a CR in the wrong place ends the headers early for Python's parser, but not for a proxy
        for line in ["X: a\r", "X: a\rb", "X: a\r\r", "\r"]:
            for before in [[], ["X-First: 1"]]:
                answer = self.raw(["GET /api/config HTTP/1.1", "Host: localhost", *before, line,
                                   f"Content-Length: {n}"], HIDDEN)
                self.assertEqual(statuses(answer), [431], line)
        with contextlib.redirect_stderr(io.StringIO()):  # a line in the log
            self.assertEqual(self.raw(["GET /api/config HTTP/1.1\r", "Host: localhost"], HIDDEN), b"")

        # nor when the database can't be read
        conn = sqlite3.connect(server.DB_PATH)
        conn.execute("DROP TABLE settings")
        conn.close()
        for call in ["POST /api/login", "POST /api/entries", "GET /api/foods"]:
            head = [f"{call} HTTP/1.1", "Host: localhost", f"Content-Length: {n}"]
            self.assertEqual(statuses(self.raw(head, HIDDEN)), [500], call)

    def test_barcode_lookups_from_other_websites(self):
        # an <img> can't send a header, and a script on another site can't add X-Kcal
        fake_off.hits.clear()
        path = f"/api/barcode/{fake_off.GIRA}"
        self.assertEqual(statuses(self.raw([f"GET {path} HTTP/1.1", "Host: localhost",
                                            "Connection: close"])), [403])
        self.assertEqual(self.req("OPTIONS", path, headers={
            "Origin": "https://evil.example", "Access-Control-Request-Headers": "x-kcal"})[0], 501)
        self.assertEqual(fake_off.hits, [])
        self.assertEqual(self.req("GET", path)[1]["food"]["name"], "Bread kvass")

    def test_odd_requests_get_an_answer(self):
        self.assertEqual(self.req("GET", "/" + "a" * 300)[0], 404)
        for nested in [b"[" * 60_000, b'{"a":' * 12_000]:  # took the whole server down on Alpine
            self.assertEqual(statuses(self.raw(
                ["POST /api/login HTTP/1.1", "Host: localhost", "Content-Type: application/json",
                 f"Content-Length: {len(nested)}", "Connection: close"], nested)), [400])
        status, data, _ = self.req("POST", "/api/entries", {"day": "2026-12-01", "kcal": 10 ** 400})
        self.assertEqual((status, data), (400, {"error": "kcal must be a number"}))
        status, data, _ = self.req("POST", "/api/entries", {"day": "2026-12-01", "name": "a\ud800b", "kcal": 1})
        self.assertEqual((status, data["name"]), (201, "ab"))
        for odd in [{"day": "9999-12-31"}, {"day": "0001-01-01"},
                    {"day": "2026-12-01", "created_at": "0001-01-01T00:00:00+14:00"}]:
            self.assertEqual(self.req("POST", "/api/entries", {"kcal": 1, **odd})[0], 400, odd)
        # anything unforeseen: an answer, and the connection ends
        self.assertEqual(statuses(self.raw(["GET http://[x HTTP/1.1", "Host: localhost"])), [500])
        self.set(foods=lambda *a: 1 / 0)
        answer = self.raw(["GET /api/foods HTTP/1.1", "Host: localhost"], HIDDEN)
        self.assertEqual(statuses(answer), [500])
        self.assertIn(b'{"error":"something broke in kcal', answer)

    def test_odd_values_from_elsewhere(self):
        huge, big, broken = 10 ** 400, fake_off.ean("477000000006"), fake_off.ean("477000000007")
        with mock.patch.dict(fake_off.PRODUCTS, {
            big: {"product_name": "Big", "nutriments": {"energy-kcal_100g": huge}},
            broken: {"product_name": "Bro\ud800ken", "nutriments": {"energy-kcal_100g": 100}},
        }):
            status, data, _ = self.req("GET", f"/api/barcode/{big}")
            self.assertEqual((status, data["food"], data["hint"]["name"]), (200, None, "Big"))
            status, data, _ = self.req("GET", f"/api/barcode/{broken}")
            self.assertEqual((status, data["food"]["name"]), (200, "Broken"))

        def photo(kind, **answer):
            base = fake_vision.LABEL if kind == "label" else fake_vision.MEAL
            with mock.patch.dict(fake_vision.answers, {kind: {**base, **answer}}):
                return self.req("POST", "/api/photo", {"kind": kind, "image": "eA=="})[:2]

        self.assertEqual(photo("label", per100={"kcal": huge}), (200, {"kind": "label", "readable": False}))
        status, data = photo("label", serving=huge, name="Pi\udfffzza")
        self.assertEqual((status, data["readable"], data["serving"], data["name"]), (200, True, None, "Pizza"))
        status, data = photo("meal", items=[{"name": "x", "kcal": huge}], total={"kcal": huge})
        self.assertEqual((status, data["error"]), (502, "couldn't read the photo: no usable estimate"))

    def test_nosniff(self):
        for path in ["/api/config", "/api/nope", "/app.js", "/", "/healthz", "/nope"]:
            self.assertEqual(self.req("GET", path)[2].getheader("X-Content-Type-Options"), "nosniff", path)

    # --- the log ----------------------------------------------------------------------------

    def test_log_and_start(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with mock.patch.object(type(self), "port", port):
            for password, warned in [("hunter2", True), (PASSWORD, False)]:
                proc = subprocess.Popen(
                    [sys.executable, server.__file__], text=True, encoding="utf-8",
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    env=os.environ | {"PORT": str(port), "BIND": "127.0.0.1", "KCAL_PASSWORD": password,
                                      "ALLOW_NETS": "", "ALLOW_HOSTS": "", "PYTHONIOENCODING": "utf-8",
                                      "DB_PATH": os.path.join(self.tmp.name, "log.db")})
                try:
                    start = ""
                    for line in proc.stdout:  # the first start also says it loaded the foods
                        start += line
                        if f"port {port};" in line:  # printed once it listens
                            break
                    if warned:
                        start += proc.stdout.readline()
                    else:
                        for path in ["/\x01\x1b[31m\x9b", "/" + "\x01" * 30_000, "/" + "\\" * 30_000]:
                            self.raw([f"DELETE {path} HTTP/1.1", "Host: localhost"])
                        self.raw(["GET http://[x HTTP/1.1", "Host: localhost"])
                        self.connect(send=b"GET /" + b"a" * 60_000).close()
                finally:
                    proc.terminate()
                    log = start + proc.communicate(timeout=10)[0]
                self.assertEqual("KCAL_PASSWORD is shorter than 12 characters" in log, warned)
                self.assertNotIn(password, log)
        lines = log.splitlines()[1:]
        self.assertEqual(len(lines), 5, log)  # one each, the crash included
        self.assertLess(max(map(len, lines)), 500)
        self.assertTrue(all(line.isprintable() for line in lines), log)
        self.assertIn("405 DELETE /??[31m? HTTP/1.1", lines[0])
        self.assertRegex(lines[3], r"ValueError in \w+, \w+\.py line \d+: ")


if __name__ == "__main__":
    unittest.main()
