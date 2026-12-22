"""Photos read by a model of your own (app/local_vision.py), against a fake Ollama: no model needed.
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
import local_vision  # noqa: E402
import server  # noqa: E402
import vision  # noqa: E402
import fake_claude  # noqa: E402
import fake_local  # noqa: E402
from fake_vision import LABEL, MEAL  # noqa: E402

server.Handler.log_message = lambda *a, **k: None
JPEG = b"\xff\xd8 a jpeg"


class LocalVisionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.local, cls.url = fake_local.start()
        cls.claude, cls.claude_url = fake_claude.start()
        cls.httpd = server.Server(("::", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for httpd in (cls.httpd, cls.local, cls.claude):
            httpd.shutdown()
            httpd.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        for thing in (fake_local.answers, fake_local.script, fake_local.hits, fake_local.raw_hits,
                      fake_claude.raw_hits):
            thing.clear()
        self.log = []
        for target, name, value in [
            (server, "VISION_URL", ""), (server, "DB_PATH", os.path.join(self.tmp.name, f"{self.id()}.db")),
            (local_vision, "URL", f"{self.url}/v1"), (local_vision, "MODEL", fake_local.MODEL),
            (local_vision, "EFFORT", "none"), (local_vision, "TIMEOUT", 5),
            # A key is set too, so these tests would notice a photo that goes to Claude after all.
            (vision, "KEY", fake_claude.KEY), (vision, "BASE_URL", self.claude_url),
            (vision, "log", self.log.append),
        ]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        server.init_db()

    def tearDown(self):
        self.assertEqual(fake_claude.raw_hits, [])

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
        """The page's text for a photo that fails with `step` as the server's answer."""
        if step is not None:
            fake_local.script[:] = [step]
        text = self.photo(kind, status)["error"]
        self.assertTrue(text.startswith("couldn't read the photo: "), text)
        return text.removeprefix("couldn't read the photo: ")

    # --- what goes to the model ---------------------------------------------------------------

    def test_label(self):
        res = self.photo("label", image=b"x" * 300_000, details="ignored for labels")
        self.assertEqual(res, {"kind": "label", "readable": True, "name": "Frozen pizza", "unit": "g",
                               "per": {"kcal": 250, "protein": 10.4, "fat": 9.1, "carbs": 31},
                               "serving": 300, "note": ""})
        [hit] = fake_local.hits
        self.assertEqual(hit["body"], {
            "model": "fake-vl:2b", "max_tokens": 2000, "temperature": 0, "reasoning_effort": "none",
            "stream": False,
            "messages": [
                {"role": "system", "content": vision.KINDS["label"]["system"]},
                {"role": "user", "content": [
                    {"type": "image_url", "image_url": {
                        "url": "data:image/jpeg;base64," + base64.b64encode(b"x" * 300_000).decode()}},
                    {"type": "text", "text": "Read this nutrition label."}]}],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "label", "strict": True, "schema": vision.KINDS["label"]["schema"]}},
        })
        self.assertNotIn(fake_claude.KEY, json.dumps(hit))
        self.assertEqual(len(self.log), 1)
        self.assertRegex(self.log[0], r"^photo \(label, 292 KB, fake-vl:2b\): \d+\.\d s, "
                                      r"2100 tokens in, 90 out$")

    def test_meal(self):
        res = self.photo("meal", hint="  spaghetti,   big plate ", details="2 eggs\n I ate  half ")
        self.assertEqual(res["total"], {"kcal": 703, "protein": 36.5, "fat": 21.3, "carbs": 87})
        [hit] = fake_local.hits
        self.assertEqual(hit["body"]["messages"][1]["content"][1]["text"],
                         "Estimate this meal.\nThe user describes it as: spaghetti, big plate\n"
                         "The user adds: 2 eggs; I ate half")
        self.assertNotIn("spaghetti", "".join(self.log))

    def test_thinking(self):
        local_vision.EFFORT = "medium"
        self.assertTrue(self.photo("label")["readable"])
        body = fake_local.hits[-1]["body"]
        self.assertEqual((body["reasoning_effort"], body["max_tokens"]), ("medium", 16000))

    def test_one_at_a_time(self):
        fake_local.busy["most"] = 0
        fake_local.script[:] = [0.1, 0.1, 0.1]
        threads = [threading.Thread(target=self.photo, args=("label",)) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((fake_local.busy["most"], len(fake_local.hits)), (1, 3))
        with local_vision.RUNS, mock.patch.object(local_vision, "TIMEOUT", 0.05):
            self.assertIn("other photos are still being read", self.fails(503))

    # --- what comes back ----------------------------------------------------------------------

    def test_misread_label(self):
        """Numbers that can't belong together get a note; the model's own note stays."""
        def note(own="", **per):
            fake_local.answers["label"] = {**LABEL, "note": own, "per100": {**LABEL["per100"], **per}}
            return self.photo("label")["note"]
        hint = "The calories don't match the protein, fat and carbs, so one of them may be misread."
        self.assertEqual(note(protein=1.04), "")  # too small to tell
        self.assertEqual(note(fat=0.9), hint)
        self.assertEqual(note("Blurry.", kcal=990), f"Blurry. {hint}")
        self.assertEqual(note(kcal=0, protein=0, fat=0, carbs=0), "")
        fake_local.answers["label"] = {**LABEL, "readable": False}
        self.assertEqual(self.photo("label"), {"kind": "label", "readable": False})
        # Claude's labels don't get it
        with mock.patch.object(local_vision, "URL", ""):
            fake_claude.answers["label"] = {**LABEL, "per100": {**LABEL["per100"], "fat": 0.9}}
            try:
                self.assertEqual(self.photo("label")["note"], "")
            finally:
                fake_claude.answers.clear()
                fake_claude.raw_hits.clear()

    def test_answers_with_words_around_them(self):
        for text in (f"```json\n{json.dumps(LABEL)}\n```", f"Here it is: {json.dumps(LABEL)} Enjoy!"):
            fake_local.answers["label"] = text
            self.assertEqual(self.photo("label")["name"], "Frozen pizza")

    def test_unusable_answers(self):
        unusable = "the answer from fake-vl:2b wasn't usable; try again, or use another model"
        for text in ("", "I can't see a label.", "{", '{"readable": tru}', "[1]", '{"kcal": 250}',
                     json.dumps({k: v for k, v in LABEL.items() if k != "per100"})):
            with self.subTest(text):
                fake_local.answers["label"] = text
                self.assertEqual(self.fails(502), unusable)
        for step in ({"message": {"role": "assistant", "content": None}}, {"message": None}):
            self.assertEqual(self.fails(502, step), unusable)
        for reply in ({}, {"choices": []}, {"choices": None}, {"choices": [None]}):
            self.assertEqual(self.fails(502, (200, reply)), unusable)
        self.assertEqual(self.fails(502, {"finish_reason": "length"}),
                         "fake-vl:2b ran out of room before it finished; try again, or use another model")

    # --- failures ---------------------------------------------------------------------------

    def test_server_errors(self):
        said, wrong = "the server at LOCAL_VISION_URL said: ", "there is no model server at this address"
        for status, body, code, text in [
            (400, fake_local.error("this model does not support images."), 502,
             f"{said}this model does not support images"),
            (500, {"error": "llama runner process has terminated"}, 502, f"{said}llama runner process"),
            (503, fake_local.error("Loading model"), 503, f"{said}Loading model"),
            (500, b"", 502, "the server at LOCAL_VISION_URL answered with error 500"),
            (504, b"<html>", 504, "the server at LOCAL_VISION_URL answered with error 504"),
            (404, b"404 page not found", 502, wrong),
            (404, fake_local.error("File Not Found"), 502, wrong),
            (200, b"<html>hello</html>", 502, "isn't an answer; check the address"),
            (200, [], 502, "isn't an answer; check the address"),
        ]:
            with self.subTest(status=status, body=body):
                self.assertIn(text, self.fails(code, (status, body)))
        self.assertIn("(400 this model does not support images)", self.log[0])

    def test_wrong_model_and_address(self):
        with mock.patch.object(local_vision, "MODEL", "nope:1b"):
            self.assertEqual(self.fails(502), "the server at LOCAL_VISION_URL has no model nope:1b; "
                                              "download it there, or check VISION_MODEL")
        with mock.patch.object(local_vision, "URL", f"{self.url}/v2"):
            self.assertIn("check LOCAL_VISION_URL", self.fails(502))

    def test_redirects_are_not_followed(self):
        self.assertIn("check LOCAL_VISION_URL", self.fails(502, (307, {}, {"Location": "/v1/elsewhere"})))
        self.assertEqual(fake_local.raw_hits, [("POST", "/v1/chat/completions")])

    def test_server_is_off(self):
        """It says so, and the photo doesn't go to Claude instead (see tearDown)."""
        with socket.socket() as s:  # a port with nothing behind it
            s.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{s.getsockname()[1]}/v1"
        with mock.patch.object(local_vision, "URL", url):
            self.assertEqual(self.fails(503), "kcal can't reach the server at LOCAL_VISION_URL; check "
                                              "that it is running and that the address is right")
        self.assertIn("refused", self.log[-1])

    def test_too_slow(self):
        with mock.patch.object(local_vision, "TIMEOUT", 0.2):
            self.assertEqual(self.fails(504, 0.5),
                             "fake-vl:2b took too long to answer; try again, or use a smaller model")
        while fake_local.busy["now"]:  # it still hangs, and would count in the next test
            time.sleep(0.02)

    def test_server_breaks_off(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            def hang_up():
                conn, _ = s.accept()
                conn.recv(100)
                conn.close()
            threading.Thread(target=hang_up, daemon=True).start()
            with mock.patch.object(local_vision, "URL", f"http://127.0.0.1:{s.getsockname()[1]}/v1"):
                self.assertIn("broke off", self.fails(502))

    def test_bad_images(self):
        self.assertEqual(self.req("POST", "/api/photo", {"kind": "label", "image": "not base64!"})[0], 400)
        self.assertEqual(fake_local.raw_hits, [])

    # --- switched on, or not ----------------------------------------------------------------

    def test_which_one_reads(self):
        def config():
            found = self.req("GET", "/api/config")[1]
            self.assertNotIn(self.url.removeprefix("http://"), json.dumps(found))  # open to everyone
            return found["photos"], found["photos_local"]
        self.assertEqual(config(), (True, True))
        with mock.patch.object(vision, "KEY", ""):
            self.assertEqual(config(), (True, True))
        with mock.patch.object(local_vision, "URL", ""):
            self.assertEqual(config(), (True, False))
        import fake_vision
        fake_vision.answers.clear()
        service, server.VISION_URL = fake_vision.start()
        try:
            self.assertEqual(config(), (True, False))
            self.assertTrue(self.photo("label")["readable"])
        finally:
            service.shutdown()
            service.server_close()
        self.assertEqual(fake_local.raw_hits, [])

    def test_settings(self):
        """Read from the environment; /v1 is added to a bare address."""
        show = "import local_vision as v; print([v.URL, v.MODEL, v.EFFORT, v.problem()])"
        address = "LOCAL_VISION_URL must be an address like http://ollama:11434"
        for url, seen, why in [
            ("http://ollama:11434", "http://ollama:11434/v1", None),
            (" http://ollama:11434/ ", "http://ollama:11434/v1", None),
            ("https://ai.example.com/openai/v1/", "https://ai.example.com/openai/v1", None),
            ("http://[::1]:11434", "http://[::1]:11434/v1", None),
            ("ollama:11434", "ollama:11434", address), ("http://", "http:", address),
            ("http://ollama:port", "http://ollama:port/v1", address),
            ("http://[::1", "http://[::1/v1", address), ("http://a b", "http://a b/v1", address),
            ("http://me:secret@ollama", "http://me:secret@ollama/v1", address),
        ]:
            with self.subTest(url):
                out = subprocess.run([sys.executable, "-B", "-c", show], capture_output=True, text=True, cwd=APP,
                                     env={"LOCAL_VISION_URL": url, "VISION_MODEL": " m:1b ", "VISION_EFFORT": ""})
                self.assertEqual(out.stdout.strip(), str([seen, "m:1b", "none", why]), out.stderr)

    def test_start(self):
        """kcal says what is missing instead of starting, and names the model when it does start."""
        def run(**env):
            return subprocess.run([sys.executable, "-B", str(APP / "server.py")], capture_output=True, text=True,
                                  timeout=30, env={"DB_PATH": os.path.join(self.tmp.name, "start.db"), **env})
        out = run(LOCAL_VISION_URL=self.url)
        self.assertEqual((out.returncode, out.stdout), (1, ""))
        self.assertEqual(out.stderr, "kcal: LOCAL_VISION_URL needs VISION_MODEL too, the name of a model on "
                                     "that server, such as qwen3.5:9b.\n")
        self.assertIn("must be an address", run(LOCAL_VISION_URL="ollama", VISION_MODEL="m").stderr)
        # VISION_URL wins, so the other one isn't looked at
        with mock.patch.object(server, "VISION_URL", "http://x"), mock.patch.object(local_vision, "MODEL", ""):
            self.assertFalse(server.photos_local())

    def test_command_line(self):
        photo = Path(self.tmp.name, "photo.jpg")
        photo.write_bytes(JPEG)

        def run(*args, **env):
            return subprocess.run([sys.executable, "-B", str(APP / "local_vision.py"), *args],
                                  capture_output=True, text=True, env=env)
        ready = {"LOCAL_VISION_URL": self.url, "VISION_MODEL": fake_local.MODEL}
        out = run("label", str(photo), **ready)
        self.assertEqual((out.returncode, json.loads(out.stdout)), (0, LABEL))
        self.assertIn("2100 tokens in, 90 out", out.stderr)
        out = run("meal", str(photo), **{**ready, "VISION_MODEL": "nope"})
        self.assertEqual((out.returncode, out.stdout), (1, ""))
        self.assertIn("has no model nope", out.stderr)
        self.assertIn("set LOCAL_VISION_URL and VISION_MODEL", run("label", str(photo)).stderr)
        self.assertIn("needs VISION_MODEL", run("label", str(photo), LOCAL_VISION_URL=self.url).stderr)
        self.assertIn("usage: python3 local_vision.py", run("selfie", str(photo), **ready).stderr)

    def test_meal_shape(self):
        self.assertEqual(self.photo("meal")["name"], MEAL["name"])
        fake_local.answers["meal"] = {**MEAL, "is_food": False}
        self.assertEqual(self.photo("meal"), {"kind": "meal", "is_food": False})


if __name__ == "__main__":
    unittest.main()
