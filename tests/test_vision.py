"""Photos read by the Claude API (app/vision.py), against a fake one: no internet, no real key.
Run with the others: `python3 -m unittest discover -s tests` from the repository root."""
import base64
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

APP = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP))
import server  # noqa: E402
import vision  # noqa: E402
import fake_claude  # noqa: E402
from fake_vision import LABEL, MEAL  # noqa: E402

server.Handler.log_message = lambda *a, **k: None
JPEG = b"\xff\xd8 a jpeg"


class VisionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.claude, cls.url = fake_claude.start()
        cls.httpd = server.Server(("::", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for httpd in (cls.httpd, cls.claude):
            httpd.shutdown()
            httpd.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        fake_claude.answers.clear()
        fake_claude.script.clear()
        fake_claude.hits.clear()
        fake_claude.raw_hits.clear()
        self.log = []
        for target, name, value in [
            (server, "VISION_URL", ""), (server, "DB_PATH", os.path.join(self.tmp.name, f"{self.id()}.db")),
            (vision, "KEY", fake_claude.KEY), (vision, "BASE_URL", self.url),
            (vision, "MODEL", "claude-opus-5-6"), (vision, "EFFORT", "medium"),
            (vision, "TIMEOUT", 5), (vision, "log", self.log.append),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        server.init_db()

    def req(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, body=None if body is None else json.dumps(body).encode(),
                     headers={"Content-Type": "application/json"})
        r = conn.getresponse()
        data = json.loads(r.read())
        conn.close()
        return r.status, data

    def photo(self, kind, status=200, image=JPEG, **extra):
        got, data = self.req("POST", "/api/photo", {
            "kind": kind, "image": base64.b64encode(image).decode(), **extra})
        self.assertEqual(got, status, data)
        return data

    def fails(self, status, step=None, kind="label"):
        """The page's text for a photo that fails with `step` as the API's answer."""
        if step is not None:
            fake_claude.script[:] = [step]
        text = self.photo(kind, status)["error"]
        self.assertTrue(text.startswith("couldn't read the photo: "), text)
        self.assertNotIn(vision.KEY, text + "".join(self.log))
        return text.removeprefix("couldn't read the photo: ")

    # --- what goes to the API ---------------------------------------------------------------

    def test_label(self):
        res = self.photo("label", image=b"x" * 300_000, details="ignored for labels")
        self.assertEqual(res, {"kind": "label", "readable": True, "name": "Frozen pizza", "unit": "g",
                               "per": {"kcal": 250, "protein": 10.4, "fat": 9.1, "carbs": 31},
                               "serving": 300, "note": ""})
        [hit] = fake_claude.hits  # one call per photo
        headers, body = hit["headers"], hit["body"]
        self.assertEqual((headers["x-api-key"], headers["anthropic-version"], headers["content-type"]),
                         (fake_claude.KEY, "2026-10-21", "application/json"))
        self.assertNotIn("anthropic-beta", headers)
        self.assertEqual(body, {
            "model": "claude-opus-5-6", "max_tokens": vision.MAX_TOKENS,
            "system": vision.KINDS["label"]["system"],
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                             "data": base64.b64encode(b"x" * 300_000).decode()}},
                {"type": "text", "text": "Read this nutrition label."}]}],
            "output_config": {"format": {"type": "json_schema", "schema": vision.KINDS["label"]["schema"]},
                              "effort": "medium"},
        })
        self.assertEqual(len(self.log), 1)
        self.assertRegex(self.log[0], r"^photo \(label, 292 KB, claude-opus-5-6\): \d+\.\d s, "
                                      r"end_turn, 3000 tokens in, 400 out$")

    def test_meal(self):
        res = self.photo("meal", hint="  spaghetti,   big plate ", details="2 eggs\n I ate  half ")
        self.assertEqual(res["total"], {"kcal": 703, "protein": 36.5, "fat": 21.3, "carbs": 87})
        self.assertEqual([i["grams"] for i in res["items"]], [250, 150, 30])
        [hit] = fake_claude.hits
        self.assertEqual(hit["kind"], "meal")
        self.assertEqual(hit["body"]["system"], vision.KINDS["meal"]["system"])
        self.assertIn("Trust what they say over the photo", hit["body"]["system"])
        self.assertEqual(hit["body"]["messages"][0]["content"][1]["text"],
                         "Estimate this meal.\nThe user describes it as: spaghetti, big plate\n"
                         "The user adds: 2 eggs; I ate half")
        self.assertNotIn("spaghetti", "".join(self.log))
        self.photo("meal", details="only the details")
        self.assertEqual(fake_claude.hits[-1]["body"]["messages"][0]["content"][1]["text"],
                         "Estimate this meal.\nThe user adds: only the details")

    def test_other_models(self):
        vision.MODEL = "claude-haiku-5-5"
        self.assertTrue(self.photo("label")["readable"])
        self.assertEqual(fake_claude.hits[-1]["body"]["model"], "claude-haiku-5-5")
        # a model without effort says so, and VISION_EFFORT=none leaves it out
        vision.MODEL = "claude-haiku-4-5"
        self.assertEqual(self.fails(502), "Anthropic said: This model does not support the effort parameter")
        vision.EFFORT = "none"
        self.assertTrue(self.photo("meal")["is_food"])
        self.assertNotIn("effort", fake_claude.hits[-1]["body"]["output_config"])

    def test_settings(self):
        """Read from the environment; blank (an empty line in a compose file) is the default."""
        show = "import vision as v; print([v.KEY, v.MODEL, v.EFFORT, v.BASE_URL, v.TIMEOUT])"

        def settings(**env):
            out = subprocess.run([sys.executable, "-B", "-c", show], cwd=APP, env=env, check=True,
                                 capture_output=True, text=True)
            return out.stdout.strip()

        default = "['', 'claude-opus-5-6', 'medium', 'https://api.anthropic.com', 120]"
        self.assertEqual(settings(), default)
        self.assertEqual(settings(ANTHROPIC_API_KEY=" ", VISION_MODEL="", VISION_EFFORT="",
                                  ANTHROPIC_BASE_URL=""), default)
        self.assertEqual(settings(ANTHROPIC_API_KEY="sk-1\n", VISION_MODEL="claude-haiku-5-5",
                                  VISION_EFFORT="Low", ANTHROPIC_BASE_URL="http://gateway:4000/"),
                         "['sk-1', 'claude-haiku-5-5', 'low', 'http://gateway:4000', 120]")

    def test_two_at_a_time(self):
        fake_claude.busy["most"] = 0
        fake_claude.script[:] = [0.2] * 5
        threads = [threading.Thread(target=self.photo, args=("label",)) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((len(fake_claude.hits), fake_claude.busy["most"]), (5, 2))
        # when both places stay taken, a third photo gives up instead of waiting forever
        vision.TIMEOUT = 0.1
        with vision.RUNS, vision.RUNS:
            self.assertIn("other photos are still being read", self.fails(503))
        vision.TIMEOUT = 5
        self.photo("label")

    # --- what comes back --------------------------------------------------------------------

    def test_answers(self):
        fake_claude.answers["label"] = {**LABEL, "readable": False}
        self.assertEqual(self.photo("label"), {"kind": "label", "readable": False})
        fake_claude.answers["meal"] = {**MEAL, "is_food": False}
        self.assertEqual(self.photo("meal"), {"kind": "meal", "is_food": False})
        # models up to 5.5 may change the capitals of a fixed value
        fake_claude.answers["label"] = {**LABEL, "unit": "ML"}
        self.assertEqual(self.photo("label")["unit"], "ml")
        fake_claude.answers["meal"] = {**MEAL, "confidence": "High"}
        self.assertEqual(self.photo("meal")["confidence"], "high")
        # the JSON is in the last text block
        fake_claude.script[:] = [{"content": [{"type": "text", "text": "Let me look."},
                                              {"type": "text", "text": json.dumps(LABEL)}]}]
        self.assertEqual(self.photo("label")["name"], "Frozen pizza")

    def test_unfinished_answers(self):
        cut = [{"type": "text", "text": '{"readable": true, "name": "Piz'}]
        for step, text in [
            ({"stop_reason": "refusal", "content": [], "stop_details": {"type": "refusal", "category": None}},
             "Claude declined to read this photo; try another one"),
            ({"stop_reason": "max_tokens", "content": cut},
             "Claude ran out of room before answering; try again, or lower VISION_EFFORT"),
            # the content fits the schema here, but it isn't to be trusted at this stop
            ({"stop_reason": "schema_enforcement_failed"}, "Claude's answer wasn't usable; try again"),
            ({"stop_reason": "something_new"}, "Claude's answer wasn't usable; try again"),
            ({"content": cut}, "Claude's answer wasn't usable; try again"),
            ({"content": []}, "Claude's answer wasn't usable; try again"),
            ({"content": [{"type": "text", "text": "[1]"}]}, "Claude's answer wasn't usable; try again"),
        ]:
            with self.subTest(step):
                self.assertEqual(self.fails(502, step), text)
        self.assertEqual(len(fake_claude.hits), 7)  # nothing was asked, or paid for, twice

    # --- failures ---------------------------------------------------------------------------

    def test_api_errors(self):
        error = fake_claude.error
        low = "Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing."
        for status, body, code, text in [
            (401, error("authentication_error", "invalid x-api-key"), 502, "check ANTHROPIC_API_KEY"),
            (402, error("billing_error", "Payment problem"), 502, "out of credit"),
            (400, error("invalid_request_error", low), 502, "Anthropic said: Your credit balance is too low"),
            (400, error("invalid_request_error", "You have reached your specified API usage limits."), 502,
             "Anthropic said: You have reached your specified API usage limits"),
            (403, error("permission_error", "Not in your region."), 502, "Anthropic said: Not in your region"),
            (404, error("not_found_error", "model: x"), 502,
             "no model claude-opus-5-6 for this API key; check VISION_MODEL"),
            (413, error("request_too_large", "Too big"), 400, "the image is too large"),
            (429, error("rate_limit_error", "Slow down"), 503, "too many requests to Claude"),
            (429, error("rate_limit_error", "Limits", "enforced_spend_limit_reached"), 502, "monthly spend limit"),
            (500, error("api_error", "Oops"), 502, "Anthropic had a problem (error 500)"),
            (500, error("timeout_error", "Too slow"), 504, "Claude took too long"),
            (504, error("timeout_error", "Too slow"), 504, "Claude took too long"),
            (529, error("overloaded_error", "Overloaded"), 503, "Claude is overloaded"),
            # not from Anthropic: a proxy's page, or JSON of another shape
            (404, b"<html>nope</html>", 502, "127.0.0.1 answered with error 404"),
            (502, b"", 502, "Anthropic had a problem (error 502)"),
            (400, {"error": "just text"}, 502, "127.0.0.1 answered with error 400"),
            (200, b"<html>hello</html>", 502, "127.0.0.1 sent something that isn't a Claude answer"),
            (200, [], 502, "127.0.0.1 sent something that isn't a Claude answer"),
        ]:
            with self.subTest(status=status, body=body):
                self.assertIn(text, self.fails(code, (status, body)))
        self.assertIn("(401 authentication_error req_fake123)", self.log[0])

    def test_wrong_key_and_model(self):
        vision.MODEL = "claude-nope"
        self.assertIn("no model claude-nope", self.fails(502))
        vision.KEY = "sk-ant-wrong"
        self.assertEqual(self.fails(502), "Anthropic didn't accept the API key; check ANTHROPIC_API_KEY")

    def test_key_stays_secret(self):
        # an error that quotes the key: not passed on, in the answer or the log
        quoted = fake_claude.error(f"bad {vision.KEY}", f"The key {vision.KEY} can't do this.")
        self.assertEqual(self.fails(502, (403, quoted)), "Anthropic said: The key [API key] can't do this")
        self.assertNotIn(vision.KEY, json.dumps(self.req("GET", "/api/config")))
        # characters a header can't have: http.client's own error would quote the whole key
        for key in ("sk-ant-\nfake", "sk-ant-fake\u2026", "sk ant"):
            vision.KEY = key
            self.assertIn("copy it again", self.fails(502))
        self.assertEqual(len(fake_claude.hits), 1)

    def test_redirects_are_not_followed(self):
        elsewhere, url = fake_claude.start()
        try:
            for status in (301, 302, 303, 307, 308):
                with self.subTest(status):
                    fake_claude.raw_hits.clear()
                    text = self.fails(502, (status, {}, {"Location": f"{url}/stolen"}))
                    self.assertIn("won't send your API key along", text)
                    self.assertEqual([h[:2] for h in fake_claude.raw_hits], [("POST", "/v1/messages")])
        finally:
            elsewhere.shutdown()
            elsewhere.server_close()

    def test_no_network(self):
        with socket.socket() as s:  # a port with nothing behind it
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        vision.BASE_URL = f"http://127.0.0.1:{port}"
        self.assertEqual(self.fails(503), "the kcal server can't reach 127.0.0.1; check its internet connection")
        vision.BASE_URL = "https://api.anthropic.invalid"
        gone = socket.gaierror(-2, "Name or service not known")
        with mock.patch("socket.getaddrinfo", side_effect=gone):
            with self.assertRaises(vision.VisionError) as e:
                vision.ask("label", "eA==")
        self.assertIn("can't reach api.anthropic.invalid", str(e.exception))
        self.assertIn("Name or service not known", self.log[-1])
        vision.BASE_URL = "api.anthropic.com"  # no https://
        self.assertIn("isn't a Claude answer", self.fails(502))

    def test_too_slow(self):
        vision.TIMEOUT = 0.2
        self.assertEqual(self.fails(504, 0.5), "Claude took too long to answer; try again")
        while fake_claude.busy["now"]:  # it still hangs, and would count in the next test
            time.sleep(0.02)

    def test_bad_images(self):
        # Python 3.10 decodes a lone "=" to nothing, later ones refuse it
        for image, text in [("not base64!", "not valid base64"), ("=", "not valid base64|is empty")]:
            status, data = self.req("POST", "/api/photo", {"kind": "label", "image": image})
            self.assertEqual(status, 400)
            self.assertRegex(data["error"], text)
        with mock.patch.object(vision, "MAX_IMAGE", 3):
            self.assertIn("too large", self.fails(400))
        self.assertEqual(fake_claude.raw_hits, [])

    # --- switched on, or not ----------------------------------------------------------------

    def test_not_set_up(self):
        self.assertTrue(self.req("GET", "/api/config")[1]["photos"])
        vision.KEY = ""
        self.assertFalse(self.req("GET", "/api/config")[1]["photos"])
        self.assertEqual(self.photo("label", 503)["error"],
                         "photo reading isn't set up; it needs ANTHROPIC_API_KEY or "
                         "LOCAL_VISION_URL on the kcal server")

    def test_vision_url_wins(self):
        import fake_vision
        fake_vision.answers.clear()
        service, server.VISION_URL = fake_vision.start()
        try:
            self.assertTrue(self.photo("label")["readable"])
            vision.KEY = ""
            self.assertTrue(self.req("GET", "/api/config")[1]["photos"])
            self.assertTrue(self.photo("meal")["is_food"])
        finally:
            service.shutdown()
            service.server_close()
        self.assertEqual(fake_claude.raw_hits, [])

    def test_command_line(self):
        photo = Path(self.tmp.name, "photo.jpg")
        photo.write_bytes(JPEG)

        def run(*args, **env):
            return subprocess.run([sys.executable, "-B", str(APP / "vision.py"), *args], capture_output=True,
                                  text=True, env={"ANTHROPIC_BASE_URL": self.url, **env})

        out = run("label", str(photo), ANTHROPIC_API_KEY=fake_claude.KEY)
        self.assertEqual((out.returncode, json.loads(out.stdout)), (0, LABEL))
        self.assertIn("3000 tokens in, 400 out", out.stderr)
        out = run("meal", str(photo), ANTHROPIC_API_KEY="sk-ant-wrong")
        self.assertEqual((out.returncode, out.stdout), (1, ""))
        self.assertIn("Anthropic didn't accept the API key", out.stderr)
        self.assertNotIn("sk-ant-wrong", out.stderr)
        self.assertIn("set ANTHROPIC_API_KEY", run("label", str(photo)).stderr)
        self.assertIn("usage:", run("selfie", str(photo)).stderr)

    def test_photos_are_not_stored(self):
        marker = b"PHOTO-MARKER-0123456789"
        self.photo("meal", image=marker * 50)
        for file in Path(self.tmp.name).iterdir():
            data = file.read_bytes()
            self.assertNotIn(marker, data)
            self.assertNotIn(base64.b64encode(marker * 3)[:40], data)


if __name__ == "__main__":
    unittest.main()
