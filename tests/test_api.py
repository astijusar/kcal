"""API tests: run `python3 -m unittest discover -s tests` from the repository root."""
import contextlib
import csv
import http.client
import io
import ipaddress
import json
import os
import re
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
from urllib.parse import quote

os.environ.pop("ANTHROPIC_API_KEY", None)  # yours, if you have one: tests never use it
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import server  # noqa: E402
import fake_off  # noqa: E402
import fake_vision  # noqa: E402

server.Handler.log_message = lambda *a, **k: None
server.HOSTS = {"localhost", "myserver", "kcal.example.net"}
server.PASSWORD = ""  # whatever the shell has set


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.off, server.OFF_URL = fake_off.start()
        cls.vision, server.VISION_URL = fake_vision.start()
        cls.httpd = server.Server(("::", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.off.shutdown()
        cls.off.server_close()
        cls.vision.shutdown()
        cls.vision.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        server.DB_PATH = os.path.join(self.tmp.name, f"{self.id()}.db")
        server.init_db()
        server.tries.clear()

    def set(self, name, value):
        """Change a setting of the server for this test."""
        patch = mock.patch.object(server, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def sign_in(self, password, **headers):
        """-> the Cookie header to send from then on"""
        status, data, r = self.req("POST", "/api/login", {"password": password}, headers)
        self.assertEqual((status, data), (200, {"signed_in": True}))
        return r.getheader("Set-Cookie").split(";")[0]

    def req(self, method, path, body=None, headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Content-Type": "application/json"} if body is not None or raw is not None else {}
        h["X-Kcal"] = "1"  # as the page does
        h.update(headers or {})
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        payload = r.read()
        conn.close()
        if r.getheader("Content-Type", "").startswith("application/json"):
            payload = json.loads(payload)
        return r.status, payload, r

    def add(self, day, name, kcal, p=0, f=0, c=0, **extra):
        status, entry, _ = self.req("POST", "/api/entries", {
            "day": day, "name": name, "kcal": kcal, "protein": p, "fat": f, "carbs": c, **extra,
        })
        self.assertEqual(status, 201, entry)
        return entry

    # --- entries ------------------------------------------------------------------------

    def test_entry_lifecycle_and_undo(self):
        status, e1, _ = self.req("POST", "/api/entries", {
            "day": "2026-11-11", "name": "  Greek   yogurt ", "kcal": "180,4", "protein": "12,5",
        })
        self.assertEqual(status, 201)
        self.assertEqual(e1["name"], "Greek yogurt")
        self.assertEqual(e1["kcal"], 180.4)
        self.assertEqual((e1["protein"], e1["fat"], e1["carbs"]), (12.5, 0, 0))
        self.assertEqual((e1["amount"], e1["unit"], e1["basis"], e1["per"]),
                         (None, None, "total", None))
        e2 = self.add("2026-11-11", "Chicken wrap", 540, 38, 21.04, 48)
        self.assertEqual(e2["fat"], 21.0)

        status, day, _ = self.req("GET", "/api/day/2026-11-11")
        self.assertEqual([e["id"] for e in day["entries"]], [e1["id"], e2["id"]])
        self.assertEqual(day["totals"], {"kcal": 720.4, "protein": 50.5, "fat": 21.0, "carbs": 48.0})
        self.assertIsNone(day["goal"])

        # a rename alone keeps the numbers; any value field replaces all of them
        status, e1b, _ = self.req("PATCH", f"/api/entries/{e1['id']}", {"name": "Skyr"})
        self.assertEqual(status, 200)
        self.assertEqual((e1b["name"], e1b["kcal"], e1b["protein"]), ("Skyr", 180.4, 12.5))
        status, e1b, _ = self.req("PATCH", f"/api/entries/{e1['id']}", {"kcal": 180, "fat": 1})
        self.assertEqual((e1b["name"], e1b["kcal"], e1b["protein"], e1b["fat"]),
                         ("Skyr", 180, 0, 1.0))

        # delete returns the entry; posting it back (with created_at) restores its place
        status, gone, _ = self.req("DELETE", f"/api/entries/{e1['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(gone["name"], "Skyr")
        _, day, _ = self.req("GET", "/api/day/2026-11-11")
        self.assertEqual([e["name"] for e in day["entries"]], ["Chicken wrap"])
        back = {k: v for k, v in gone.items() if k != "id"}
        self.assertEqual(self.req("POST", "/api/entries", back)[0], 201)
        _, day, _ = self.req("GET", "/api/day/2026-11-11")
        self.assertEqual([e["name"] for e in day["entries"]], ["Skyr", "Chicken wrap"])

        # an entry can move to another day
        self.req("PATCH", f"/api/entries/{e2['id']}", {"day": "2026-11-10"})
        _, day, _ = self.req("GET", "/api/day/2026-11-10")
        self.assertEqual([e["name"] for e in day["entries"]], ["Chicken wrap"])

    def test_amounts_and_per_100(self):
        # per 100 g: totals are worked out from the amount, unrounded, and per comes back exact
        status, oats, _ = self.req("POST", "/api/entries", {
            "day": "2026-11-11", "name": "Oats", "amount": "45", "unit": "g",
            "per": {"kcal": 389, "protein": "12,5", "fat": 6.9, "carbs": 66.3},
        })
        self.assertEqual(status, 201, oats)
        self.assertEqual((oats["amount"], oats["unit"], oats["basis"]), (45.0, "g", "per"))
        self.assertAlmostEqual(oats["kcal"], 175.05)
        self.assertAlmostEqual(oats["protein"], 5.625)
        self.assertEqual(oats["per"], {"kcal": 389.0, "protein": 12.5, "fat": 6.9, "carbs": 66.3})

        # whole portion with an amount: per is worked out too; ml works the same way
        wrap = self.add("2026-11-11", "Chicken wrap", 540, 38, 21, 48, amount=250)
        self.assertEqual((wrap["unit"], wrap["basis"]), ("g", "total"))
        self.assertEqual(wrap["per"], {"kcal": 216.0, "protein": 15.2, "fat": 8.4, "carbs": 19.2})
        milk = self.add("2026-11-11", "Milk", 0, amount=200, unit="ml",
                        per={"kcal": 42, "protein": 3.4, "fat": 1, "carbs": 5})
        self.assertEqual((milk["kcal"], milk["unit"]), (84.0, "ml"))

        _, day, _ = self.req("GET", "/api/day/2026-11-11")
        self.assertEqual(day["totals"], {"kcal": 799.0, "protein": 50.4, "fat": 26.1, "carbs": 87.8})

        # undo: an entry POSTed back exactly as returned keeps its unrounded totals
        _, gone, _ = self.req("DELETE", f"/api/entries/{oats['id']}")
        status, again, _ = self.req("POST", "/api/entries", {k: v for k, v in gone.items() if k != "id"})
        self.assertEqual(status, 201)
        self.assertEqual({k: again[k] for k in ("kcal", "protein", "basis", "per", "created_at")},
                         {k: oats[k] for k in ("kcal", "protein", "basis", "per", "created_at")})

        # editing: switch the oats to a whole-portion entry without an amount, and back
        _, e, _ = self.req("PATCH", f"/api/entries/{again['id']}", {"kcal": 200, "amount": None})
        self.assertEqual((e["kcal"], e["amount"], e["unit"], e["basis"], e["per"]),
                         (200, None, None, "total", None))
        _, e, _ = self.req("PATCH", f"/api/entries/{again['id']}",
                           {"amount": 60, "per": {"kcal": 389}})
        self.assertAlmostEqual(e["kcal"], 233.4)
        self.assertEqual((e["basis"], e["name"]), ("per", "Oats"))

        # foods carry the latest amount and basis, so a re-log can scale
        _, data, _ = self.req("GET", "/api/foods?q=oat")
        food = data["foods"][0]
        self.assertEqual((food["name"], food["amount"], food["unit"], food["basis"], food["uses"]),
                         ("Oats", 60.0, "g", "per", 1))
        self.assertEqual(food["per"]["kcal"], 389.0)
        self.assertNotIn("id", food)

        _, hist, _ = self.req("GET", "/api/history")
        self.assertEqual(hist["days"][0]["kcal"], 857.4)

    def test_count_units(self):
        # per 1 of a count unit: two eggs at 72 kcal each
        eggs = self.add("2026-11-11", "Egg", 0, amount=2, unit="pc",
                        per={"kcal": 72, "protein": 6.3, "fat": 4.8, "carbs": 0.4})
        self.assertEqual((eggs["amount"], eggs["unit"], eggs["basis"]), (2.0, "pc", "per"))
        self.assertEqual((eggs["kcal"], eggs["protein"]), (144.0, 12.6))
        self.assertEqual(eggs["per"], {"kcal": 72.0, "protein": 6.3, "fat": 4.8, "carbs": 0.4})

        # amounts keep two decimals ("0.25 cup"); per values stay per 1 cup
        rice = self.add("2026-11-11", "Rice", 0, amount="0,25", unit="cup", per={"kcal": 685})
        self.assertEqual((rice["amount"], rice["kcal"], rice["per"]["kcal"]), (0.25, 171.25, 685.0))

        # one of a count unit can be a whole meal: per-100 caps don't apply, entry caps do
        pizza = self.add("2026-11-11", "Pizza", 0, amount=1.5, unit="serving",
                         per={"kcal": 1200, "protein": 150, "carbs": 140})
        self.assertEqual((pizza["kcal"], pizza["protein"]), (1800.0, 225.0))

        # whole portion in tbsp: per is per 1 tbsp, so a re-log scales by spoons
        oil = self.add("2026-11-11", "Olive oil", 238, 0, 27, amount=2, unit="tbsp")
        self.assertEqual((oil["basis"], oil["per"]["kcal"], oil["per"]["fat"]), ("total", 119.0, 13.5))
        _, data, _ = self.req("GET", "/api/foods?q=olive")
        self.assertEqual((data["foods"][0]["unit"], data["foods"][0]["per"]["kcal"]), ("tbsp", 119.0))

        # every unit is accepted; undo of a per-piece entry restores it exactly
        for unit in server.UNITS:
            self.add("2026-11-12", unit, 10, amount=3, unit=unit)
        _, gone, _ = self.req("DELETE", f"/api/entries/{eggs['id']}")
        _, back, _ = self.req("POST", "/api/entries", {k: v for k, v in gone.items() if k != "id"})
        self.assertEqual({k: back[k] for k in ("kcal", "basis", "per", "unit", "created_at")},
                         {k: eggs[k] for k in ("kcal", "basis", "per", "unit", "created_at")})

    def test_migration_from_v1(self):
        # a database made by the first version: no amount/unit/basis columns, user_version 1
        import sqlite3
        path = os.path.join(self.tmp.name, "v1.db")
        conn = sqlite3.connect(path)
        conn.executescript("""
            CREATE TABLE goals (effective_from TEXT PRIMARY KEY, kcal INTEGER NOT NULL,
                protein REAL NOT NULL DEFAULT 0, fat REAL NOT NULL DEFAULT 0,
                carbs REAL NOT NULL DEFAULT 0);
            CREATE TABLE entries (id INTEGER PRIMARY KEY, day TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '', kcal INTEGER NOT NULL,
                protein REAL NOT NULL DEFAULT 0, fat REAL NOT NULL DEFAULT 0,
                carbs REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
            INSERT INTO goals VALUES ('2026-11-11', 2200, 160, 70, 230);
            INSERT INTO entries (day, name, kcal, protein, created_at)
                VALUES ('2026-11-11', 'Skyr', 120, 20, '2026-11-11T08:00:00.000Z');
            PRAGMA user_version = 1;
        """)
        conn.close()
        server.DB_PATH = path
        server.init_db()
        server.init_db()  # a second start changes nothing
        conn = sqlite3.connect(path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], server.SCHEMA_VERSION)
        conn.close()
        _, day, _ = self.req("GET", "/api/day/2026-11-11")
        self.assertEqual(len(day["entries"]), 1)
        old = day["entries"][0]
        self.assertEqual((old["name"], old["kcal"], old["amount"], old["basis"]),
                         ("Skyr", 120, None, "total"))
        self.assertEqual((day["goal"]["kcal"], day["goal"]["weight"]), (2200, None))
        new = self.add("2026-11-11", "Oats", 0, amount=40, per={"kcal": 389})
        self.assertAlmostEqual(new["kcal"], 155.6)
        self.req("PUT", "/api/goal", {"from": "2026-11-12", "kcal": 2000, "weight": 72})
        self.assertEqual(self.req("GET", "/api/goal?day=2026-11-12")[1]["goal"]["weight"], 72)

    def test_migration_from_v5(self):
        # version 6 added the goal weight column to goals
        import sqlite3
        path = os.path.join(self.tmp.name, "v5.db")
        conn = sqlite3.connect(path)
        conn.executescript(server.SCHEMA.replace(
            "    carbs   REAL NOT NULL DEFAULT 0,\n    weight  REAL                       -- goal weight in kg; NULL = none\n",
            "    carbs   REAL NOT NULL DEFAULT 0\n"))
        conn.executescript("""
            INSERT INTO goals VALUES ('2026-11-11', 2200, 160, 70, 230);
            PRAGMA user_version = 5;
        """)
        self.assertNotIn("weight", [r[1] for r in conn.execute("PRAGMA table_info(goals)")])
        conn.close()
        server.DB_PATH = path
        server.init_db()
        server.init_db()
        conn = sqlite3.connect(path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 6)
        conn.close()
        self.assertEqual(self.req("GET", "/api/goal?day=2026-12-07")[1]["goal"],
                         {"effective_from": "2026-11-11", "kcal": 2200, "protein": 160.0,
                          "fat": 70.0, "carbs": 230.0, "weight": None})

    def test_migration_from_v2(self):
        # version 2 named the per-100 basis "per100"; version 3 calls it "per" (any unit)
        import sqlite3
        path = os.path.join(self.tmp.name, "v2.db")
        server.DB_PATH = path
        server.init_db()
        conn = sqlite3.connect(path)
        conn.executescript("""
            INSERT INTO entries (day, name, kcal, created_at, amount, unit, basis) VALUES
                ('2026-11-11', 'Oats', 175.05, '2026-11-11T08:00:00.000Z', 45, 'g', 'per100'),
                ('2026-11-11', 'Wrap', 540, '2026-11-11T09:00:00.000Z', 250, 'g', 'total');
            PRAGMA user_version = 2;
        """)
        conn.close()
        server.init_db()
        _, day, _ = self.req("GET", "/api/day/2026-11-11")
        self.assertEqual([(e["name"], e["basis"]) for e in day["entries"]],
                         [("Oats", "per"), ("Wrap", "total")])
        self.assertEqual(day["entries"][0]["per"]["kcal"], 389.0)

    def test_quick_add_without_name(self):
        e = self.add("2026-11-11", "", 250)
        self.assertEqual(e["name"], "")
        _, data, _ = self.req("GET", "/api/foods?q=")
        self.assertEqual(data["foods"], [])

    def test_entry_validation(self):
        base = {"day": "2026-11-11", "name": "x", "kcal": 100}
        bad = [
            ({**base, "kcal": None}, "kcal is required"),
            ({**base, "kcal": ""}, "kcal is required"),
            ({k: v for k, v in base.items() if k != "kcal"}, "kcal is required"),
            ({**base, "kcal": -1}, "between"),
            ({**base, "kcal": 20001}, "between"),
            ({**base, "kcal": "abc"}, "must be a number"),
            ({**base, "kcal": True}, "must be a number"),
            ({**base, "protein": "1e999"}, "must be a number"),
            ({**base, "fat": -0.5}, "between"),
            ({**base, "day": "2026-02-30"}, "not a real date"),
            ({**base, "day": "11/11/2026"}, "must be a date"),
            ({**base, "name": 5}, "name must be text"),
            ({**base, "created_at": "2026-11-11T10:00:00"}, "time zone"),
            ({**base, "amount": 0}, "amount must be above 0"),
            ({**base, "amount": "abc"}, "amount must be a number"),
            ({**base, "amount": 10001}, "between"),
            ({**base, "amount": 50, "unit": "kg"}, "unit must be one of g, ml, oz, fl oz, pc, tsp"),
            ({**base, "amount": 50, "unit": ["g"]}, "unit must be one of"),
            ({**base, "basis": "per"}, "needs an amount"),
            ({**base, "basis": "per100", "amount": 5}, "basis must be total or per"),
            ({"day": "2026-11-11", "per": {"kcal": 100}}, "need an amount"),
            ({"day": "2026-11-11", "amount": 50, "per": [100]}, "per must be an object"),
            ({"day": "2026-11-11", "amount": 50, "per": {"fat": 5}}, "kcal per 100 g is required"),
            ({"day": "2026-11-11", "amount": 50, "unit": "ml", "per": {"kcal": 1001}},
             "kcal per 100 ml must be between 0 and 1000"),
            ({"day": "2026-11-11", "amount": 50, "per": {"kcal": 100, "carbs": 101}},
             "carbs per 100 g must be between"),
            ({"day": "2026-11-11", "amount": 5000, "per": {"kcal": 900}}, "would be over 20000"),
            ({"day": "2026-11-11", "amount": 1, "unit": "tbsp", "per": {"kcal": 20001}},
             "kcal per tbsp must be between 0 and 20000"),
            ({"day": "2026-11-11", "amount": 30, "unit": "pc", "per": {"kcal": 700}},
             "kcal for 30 pc would be over 20000"),
        ]
        for body, msg in bad:
            status, data, _ = self.req("POST", "/api/entries", body)
            self.assertEqual(status, 400, body)
            self.assertIn(msg, data["error"], body)

        e = self.add("2026-11-11", "x", 1)
        self.assertEqual(self.req("PATCH", f"/api/entries/{e['id']}", {})[0], 400)
        self.assertEqual(self.req("PATCH", "/api/entries/999", {"kcal": 1})[0], 404)
        self.assertEqual(self.req("DELETE", "/api/entries/999")[0], 404)
        self.assertEqual(self.req("PUT", "/api/entries", {})[0], 405)
        self.assertEqual(self.req("GET", "/api/nope")[0], 404)
        self.assertEqual(self.req("GET", "/api/day/yesterday")[0], 400)

    def test_body_rules(self):
        # no JSON content type: refused, so cross-site form posts can't write
        status, _, _ = self.req("POST", "/api/entries", raw=b'{"day":"2026-11-11","kcal":1}',
                                headers={"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        self.assertEqual(self.req("POST", "/api/entries", raw=b"{nope")[0], 400)
        self.assertEqual(self.req("POST", "/api/entries", raw=b"[1]")[0], 400)
        self.assertEqual(self.req("POST", "/api/entries", raw=b"x" * (server.MAX_BODY + 1))[0], 413)

    # --- goals --------------------------------------------------------------------------

    def test_goal_history(self):
        _, data, _ = self.req("GET", "/api/goal?day=2026-11-11")
        self.assertIsNone(data["goal"])

        status, data, _ = self.req("PUT", "/api/goal", {
            "from": "2026-11-10", "kcal": 2200, "protein": "160", "fat": 70, "carbs": 230,
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["goal"]["kcal"], 2200)
        self.req("PUT", "/api/goal", {"from": "2026-11-15", "kcal": 1900, "protein": 170})

        def kcal_goal(day):
            return self.req("GET", f"/api/goal?day={day}")[1]["goal"]["kcal"]

        self.assertEqual(kcal_goal("2026-11-01"), 2200)  # before the first goal: the first goal
        self.assertEqual(kcal_goal("2026-11-14"), 2200)  # old days keep their goal
        self.assertEqual(kcal_goal("2026-11-15"), 1900)
        self.assertEqual(kcal_goal("2027-01-01"), 1900)

        # a second change on the same day replaces that day's goal
        self.req("PUT", "/api/goal", {"from": "2026-11-15", "kcal": 1950})
        self.assertEqual(kcal_goal("2026-11-20"), 1950)
        _, day, _ = self.req("GET", "/api/day/2026-11-20")
        self.assertEqual(day["goal"], {"effective_from": "2026-11-15", "kcal": 1950,
                                       "protein": 0, "fat": 0, "carbs": 0, "weight": None})

        self.assertEqual(self.req("PUT", "/api/goal", {"from": "2026-11-15", "kcal": 0})[0], 400)
        self.assertEqual(self.req("PUT", "/api/goal", {"kcal": 2000})[0], 400)

    def test_goal_weight(self):
        status, data, _ = self.req("PUT", "/api/goal", {
            "from": "2026-12-05", "kcal": 2100, "protein": 130, "weight": "71,964"})
        self.assertEqual((status, data["goal"]["weight"]), (200, 71.96))
        self.assertEqual(self.req("GET", "/api/day/2026-12-08")[1]["goal"]["weight"], 71.96)
        # a goal weight goes with that goal: older goals keep theirs (none here)
        self.req("PUT", "/api/goal", {"from": "2026-12-01", "kcal": 2200})
        self.assertIsNone(self.req("GET", "/api/goal?day=2026-12-03")[1]["goal"]["weight"])
        # saving the same day again replaces it; blank or null means no goal weight
        for blank in ("", None, "  "):
            self.req("PUT", "/api/goal", {"from": "2026-12-05", "kcal": 2100, "weight": 75})
            _, data, _ = self.req("PUT", "/api/goal", {"from": "2026-12-05", "kcal": 2100,
                                                       "weight": blank})
            self.assertIsNone(data["goal"]["weight"])
            self.assertIsNone(self.req("GET", "/api/goal?day=2026-12-05")[1]["goal"]["weight"])
        for bad, msg in ((19, "goal weight must be between 20 and 400"),
                         (401, "goal weight must be between 20 and 400"),
                         ("heavy", "goal weight must be a number"), (True, "goal weight must be a number")):
            status, data, _ = self.req("PUT", "/api/goal", {"from": "2026-12-05", "kcal": 2100,
                                                            "weight": bad})
            self.assertEqual((status, data["error"]), (400, msg))

    # --- food search --------------------------------------------------------------------

    def test_food_search(self):
        t = "2026-11-{:02d}T08:00:00Z".format
        self.add("2026-11-01", "Greek yogurt", 150, 10, created_at=t(1))
        self.add("2026-11-02", "greek YOGURT", 160, 11, created_at=t(2))
        self.add("2026-11-03", "Greek yogurt", 180, 12.5, created_at=t(3))
        self.add("2026-11-04", "Varškė", 210, 30, created_at=t(4))
        self.add("2026-11-05", "Frozen yogurt bar", 120, created_at=t(5))
        self.add("2026-11-06", "Yogurt drink", 90, created_at=t(6))
        self.add("2026-11-07", "", 300, created_at=t(7))

        def search(q):
            return self.req("GET", f"/api/foods?q={quote(q)}")[1]["foods"]

        recent = search("")
        self.assertEqual([f["name"] for f in recent],
                         ["Yogurt drink", "Frozen yogurt bar", "Varškė", "Greek yogurt"])
        greek = recent[-1]
        self.assertEqual((greek["kcal"], greek["protein"], greek["uses"]), (180, 12.5, 3))

        # name starts with it, then a word starts with it, then anywhere; more uses first
        self.assertEqual([f["name"] for f in search("yog")],
                         ["Yogurt drink", "Greek yogurt", "Frozen yogurt bar"])
        self.assertEqual([f["name"] for f in search("yog gre")], ["Greek yogurt"])
        self.assertEqual([f["name"] for f in search("varske")], ["Varškė"])
        self.assertEqual([f["name"] for f in search("VARŠ")], ["Varškė"])
        self.assertEqual(search("pizza"), [])
        self.assertEqual(len(self.req("GET", "/api/foods?q=&limit=2")[1]["foods"]), 2)

    # --- food database: barcodes, Open Food Facts, USDA -------------------------------

    def lookup(self, code):
        status, res, _ = self.req("GET", f"/api/barcode/{code}")
        self.assertEqual(status, 200, res)
        return res

    def test_barcode_from_open_food_facts(self):
        fake_off.hits.clear()
        res = self.lookup(fake_off.JELLIES)
        self.assertEqual(res["barcode"], fake_off.JELLIES)
        self.assertFalse(res["offline"])
        food = res["food"]
        self.assertEqual((food["source"], food["name"], food["brand"], food["unit"]),
                         ("off", "Fruit jellies", "Testini", "g"))
        self.assertEqual(food["per"], {"kcal": 310, "protein": 0, "fat": 0.3, "carbs": 76.5})
        self.assertEqual(food["portions"], {})
        # saved: the second scan doesn't ask OFF again
        self.assertEqual(self.lookup(fake_off.JELLIES)["food"], food)
        self.assertEqual(fake_off.hits, [fake_off.JELLIES])

        # kJ only, ml, no name in the main language, serving size, numbers as strings with commas
        gira = self.lookup(fake_off.GIRA)["food"]
        self.assertEqual((gira["name"], gira["brand"], gira["unit"]),
                         ("Bread kvass", "Testini Drinks", "ml"))
        self.assertEqual(gira["per"], {"kcal": 35.9, "protein": 0.1, "fat": 0, "carbs": 8.5})
        self.assertEqual(gira["portions"], {"serving": 330})

        # OFF knows a name but no values, or values that make no sense: a hint, nothing saved
        for code, name in [(fake_off.NAME_ONLY, "Riešutų batonėlis"), (fake_off.GARBAGE, "Typo")]:
            res = self.lookup(code)
            self.assertIsNone(res["food"])
            self.assertEqual(res["hint"]["name"], name)
            self.assertFalse(res["offline"])
        self.assertEqual(self.lookup(fake_off.NAME_ONLY)["hint"]["brand"], "Testini Bars")
        # unknown to OFF; OFF broken; OFF unreachable
        self.assertEqual(self.lookup(fake_off.UNKNOWN),
                         {"barcode": fake_off.UNKNOWN, "food": None, "hint": None, "offline": False})
        self.assertTrue(self.lookup(fake_off.BROKEN)["offline"])
        saved_url = server.OFF_URL
        try:
            server.OFF_URL = "http://127.0.0.1:9/api/v2/product/{code}"  # nothing listens on 9
            self.assertTrue(self.lookup(fake_off.UNKNOWN)["offline"])
        finally:
            server.OFF_URL = saved_url
        with sqlite3.connect(server.DB_PATH) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM foods").fetchone()[0], 2)

    def test_product_name_language(self):
        def names(lang):
            with sqlite3.connect(server.DB_PATH) as conn:
                conn.execute("DELETE FROM foods")  # so OFF is asked again
            server.OFF_LANG = lang
            return [self.lookup(c)["food"]["name"] for c in (fake_off.GIRA, fake_off.JELLIES)]

        saved = server.OFF_LANG
        self.assertEqual(saved, "en")
        try:
            self.assertEqual(names("lt"), ["Duonos gira", "Fruit jellies"])  # only one has a lt name
            self.assertEqual(names("uk"), ["Bread kvass", "Фруктове желе"])
            self.assertEqual(names("en"), ["Bread kvass", "Fruit jellies"])
        finally:
            server.OFF_LANG = saved

    def test_barcode_numbers(self):
        upc = "036000291452"  # a UPC-A; its EAN-13 form has a leading 0
        self.assertEqual(self.lookup(upc)["barcode"], "0" + upc)
        self.assertEqual(self.lookup(" 4770000000084 ".replace(" ", "%20"))["barcode"],
                         fake_off.JELLIES)
        self.assertEqual(self.lookup("12345670")["barcode"], "12345670")  # EAN-8: no check
        for bad in ["4770000000085", "4823077", "abc", "123456789012345", "48230776028a3"]:
            status, res, _ = self.req("GET", f"/api/barcode/{bad}")
            self.assertEqual(status, 400, bad)
        self.assertEqual(self.req("DELETE", f"/api/barcode/{fake_off.JELLIES}")[0], 405)

    def test_save_product(self):
        code = fake_off.UNKNOWN
        body = {"name": " Riešutų batonėlis ", "brand": "Testini Bars", "unit": "g",
                "per": {"kcal": "512,5", "protein": 7, "fat": 28, "carbs": 57},
                "portions": {"pc": 12.5, "serving": ""}}
        status, res, _ = self.req("PUT", f"/api/barcode/{code}", body)
        self.assertEqual(status, 200, res)
        food = res["food"]
        self.assertEqual((food["source"], food["barcode"], food["name"]), ("mine", code, "Riešutų batonėlis"))
        self.assertEqual(food["per"], {"kcal": 512.5, "protein": 7, "fat": 28, "carbs": 57})
        self.assertEqual(food["portions"], {"pc": 12.5})
        fake_off.hits.clear()
        self.assertEqual(self.lookup(code)["food"], food)
        self.assertEqual(fake_off.hits, [])  # saved products never go to OFF

        # your values replace what OFF said, and stay yours
        off = self.lookup(fake_off.JELLIES)["food"]
        _, res, _ = self.req("PUT", f"/api/barcode/{fake_off.JELLIES}", {
            "name": "Fruit jellies, red", "brand": "Testini", "unit": "g",
            "per": {"kcal": 330, "carbs": 80}, "portions": {"pc": 9}})
        self.assertEqual(res["food"]["id"], off["id"])
        self.assertEqual((res["food"]["source"], res["food"]["name"]), ("mine", "Fruit jellies, red"))
        self.assertEqual(res["food"]["per"], {"kcal": 330, "protein": 0, "fat": 0, "carbs": 80})

        def bad(change, message):
            status, res, _ = self.req("PUT", f"/api/barcode/{code}", {**body, **change})
            self.assertEqual(status, 400, change)
            self.assertIn(message, res["error"])

        bad({"name": "  "}, "name is required")
        bad({"unit": "pc"}, "unit must be g or ml")
        bad({"per": None}, "per must be an object")
        bad({"per": {"protein": 3}}, "kcal per 100 g is required")
        bad({"per": {"kcal": 1200}}, "between 0 and 1000")
        bad({"portions": {"g": 5}}, "portions are for pc")
        bad({"portions": {"pc": 6000}}, "between 0 and 5000")
        bad({"portions": [1]}, "portions must be an object")
        self.assertEqual(self.req("PUT", "/api/barcode/123", body)[0], 400)

    def test_database_search(self):
        def usda(ref, name, kcal, portions="{}"):
            conn.execute(
                "INSERT INTO foods (source, ref, name, folded, kcal, portions, updated_at) "
                "VALUES ('usda', ?, ?, ?, ?, ?, 'x')", (ref, name, server.fold(name), kcal, portions))

        with sqlite3.connect(server.DB_PATH) as conn:
            usda("1", "Rice, white, long-grain, regular, enriched, cooked", 130, '{"cup": 158}')
            usda("2", "Rice, brown, cooked", 123)
            usda("3", "Crackers, rice", 392)
            usda("4", "Candies, licorice", 375)
            usda("5", "100% juice", 46)
        self.req("PUT", f"/api/barcode/{fake_off.UNKNOWN}", {
            "name": "Rice cakes", "brand": "Ūkiška", "unit": "g", "per": {"kcal": 380}})
        self.add("2026-11-01", "Rice, brown, cooked", 200)

        def search(q):
            _, res, _ = self.req("GET", f"/api/foods?q={quote(q)}")
            return [f["name"] for f in res["foods"]], [f["name"] for f in res["db"]]

        # yours before USDA, then shorter names; already logged names only in the first list
        self.assertEqual(search("rice"), (
            ["Rice, brown, cooked"],
            ["Rice cakes", "Rice, white, long-grain, regular, enriched, cooked", "Crackers, rice",
             "Candies, licorice"]))
        _, res, _ = self.req("GET", "/api/foods?q=rice%20white")
        self.assertEqual(res["db"][0]["per"]["kcal"], 130)
        self.assertEqual(res["db"][0]["portions"], {"cup": 158})
        self.assertEqual(res["db"][0]["source"], "usda")
        self.assertEqual(search("ukiska")[1], ["Rice cakes"])  # brand, accents folded
        self.assertEqual(search("r")[1], [])   # one letter: too broad for the database
        # a food logged before gets the weights the database has under its name
        self.add("2026-11-02", "Rice, white, long-grain, regular, enriched, cooked", 200)
        _, res, _ = self.req("GET", "/api/foods?q=rice%20cooked")
        self.assertEqual({f["name"]: f["weights"] for f in res["foods"]},
                         {"Rice, white, long-grain, regular, enriched, cooked": {"unit": "g", "portions": {"cup": 158}},
                          "Rice, brown, cooked": None})
        self.assertEqual(search("")[1], [])
        self.assertEqual(search("%")[1], [])   # LIKE wildcards are plain characters
        self.assertEqual(search("100%")[1], ["100% juice"])
        _, res, _ = self.req("GET", "/api/foods?q=ri&limit=2")
        self.assertEqual(len(res["db"]), 2)

    # --- photos through a service at VISION_URL (the Claude API: test_vision.py) ---------

    def photo(self, kind, hint=None, image=b"\xff\xd8 a jpeg", status=200, details=None):
        import base64
        body = {"kind": kind, "image": base64.b64encode(image).decode()}
        if hint is not None:
            body["hint"] = hint
        if details is not None:
            body["details"] = details
        got, res, _ = self.req("POST", "/api/photo", body)
        self.assertEqual(got, status, res)
        return res

    def test_photo_label(self):
        fake_vision.answers.clear()
        fake_vision.hits.clear()
        res = self.photo("label", image=b"x" * 300_000)  # bigger than the usual 64 KB body limit
        self.assertEqual(res, {"kind": "label", "readable": True, "name": "Frozen pizza", "unit": "g",
                               "per": {"kcal": 250, "protein": 10.4, "fat": 9.1, "carbs": 31},
                               "serving": 300, "note": ""})
        self.assertEqual(fake_vision.hits, [("label", "", "", 300_000)])
        self.photo("label", details="ignored for labels")
        self.assertEqual(fake_vision.hits[-1][2], "")
        # unreadable, or numbers that can't be per 100 g: "couldn't read it", not a crash
        for answer in [{"readable": False}, {**fake_vision.LABEL, "per100": {"kcal": 4500}},
                       {**fake_vision.LABEL, "per100": "250"}, {"what": 1}]:
            fake_vision.answers["label"] = answer
            self.assertEqual(self.photo("label"), {"kind": "label", "readable": False}, answer)
        fake_vision.answers["label"] = {**fake_vision.LABEL, "serving": 0, "unit": "pc", "name": 5}
        res = self.photo("label")
        self.assertEqual((res["serving"], res["unit"], res["name"]), (None, "g", ""))
        fake_vision.answers.clear()

    def test_photo_meal(self):
        fake_vision.answers.clear()
        fake_vision.hits.clear()
        res = self.photo("meal", hint="  spaghetti,   big plate ")
        self.assertEqual(fake_vision.hits[0][:3], ("meal", "spaghetti, big plate", ""))
        self.assertEqual(res["name"], "Spaghetti bolognese with parmesan")
        self.assertEqual([i["grams"] for i in res["items"]], [250, 150, 30])
        # totals are the items' sums, not what the model claimed
        self.assertEqual(res["total"], {"kcal": 703, "protein": 36.5, "fat": 21.3, "carbs": 87})
        self.assertEqual((res["confidence"], res["is_food"]), ("medium", True))
        fake_vision.answers["meal"] = {"is_food": False}
        self.assertEqual(self.photo("meal"), {"kind": "meal", "is_food": False})
        fake_vision.answers["meal"] = {"is_food": True, "name": "Soup", "items": [],
                                       "total": {"kcal": 250, "protein": 12}, "confidence": "sure"}
        res = self.photo("meal")
        self.assertEqual((res["total"]["kcal"], res["total"]["fat"], res["confidence"]), (250, 0, "low"))
        fake_vision.answers["meal"] = {"is_food": True, "items": [], "total": None}
        self.assertEqual(self.photo("meal", status=502)["error"], "couldn't read the photo: no usable estimate")
        fake_vision.answers.clear()

    def test_photo_meal_details(self):
        fake_vision.answers.clear()
        fake_vision.hits.clear()
        # lines become "; "-separated, whitespace and control characters go, 500 characters at most
        res = self.photo("meal", hint="Plov", details=" 2 eggs  fried in butter\r\n\n I ate\thalf\u200b \n")
        self.assertEqual(fake_vision.hits[-1][1:3], ("Plov", "2 eggs fried in butter; I ate half"))
        self.assertTrue(res["assumptions"].endswith("(name: Plov; details: 2 eggs fried in butter; I ate half)"))
        self.photo("meal", details="x" * 900)
        self.assertEqual(fake_vision.hits[-1][2], "x" * 500)
        for junk in (5, None, ["a"]):
            self.photo("meal", details=junk)
            self.assertEqual(fake_vision.hits[-1][2], "", junk)
        # the notes that come back are no longer cut at the 120 characters of a name
        long_note = "The sauce decides most of it, " * 6
        fake_vision.answers["meal"] = {**fake_vision.MEAL, "assumptions": long_note}
        self.assertEqual(self.photo("meal")["assumptions"], long_note.strip())
        fake_vision.answers.clear()

    def test_photo_errors(self):
        fake_vision.answers.clear()
        self.assertIn("something went wrong", self.photo("meal", hint="fail", status=502)["error"])
        fake_vision.answers["label"] = 400
        self.assertEqual(self.photo("label", status=400)["error"],
                         "couldn't read the photo: claude: something went wrong")
        fake_vision.answers.clear()
        self.assertEqual(self.req("POST", "/api/photo", {"kind": "selfie", "image": "eA=="})[0], 400)
        self.assertEqual(self.req("POST", "/api/photo", {"kind": "label"})[0], 400)
        self.assertEqual(self.req("GET", "/api/photo")[0], 405)
        # the bigger body limit is only for photos
        self.assertEqual(self.req("POST", "/api/entries", {"day": "2026-11-13", "name": "x" * 70_000,
                                                           "kcal": 1})[0], 413)
        saved = server.VISION_URL
        try:
            server.VISION_URL = "http://127.0.0.1:9"  # nothing running there
            self.assertEqual(self.photo("label", status=503)["error"],
                             "couldn't read the photo: the service at VISION_URL doesn't answer")
        finally:
            server.VISION_URL = saved

    # --- history ------------------------------------------------------------------------

    def test_history_pages(self):
        self.req("PUT", "/api/goal", {"from": "2026-11-09", "kcal": 2000})
        self.add("2026-11-09", "a", 1000, 50)
        self.add("2026-11-09", "b", 500, 20.5)
        self.add("2026-11-10", "c", 2500)
        self.add("2026-11-11", "d", 300)

        _, page, _ = self.req("GET", "/api/history?limit=2")
        self.assertEqual([d["day"] for d in page["days"]], ["2026-11-11", "2026-11-10"])
        self.assertTrue(page["more"])
        self.assertEqual(page["days"][1]["goal"]["kcal"], 2000)

        _, page, _ = self.req("GET", "/api/history?limit=2&before=2026-11-10")
        self.assertEqual(page["days"], [{
            "day": "2026-11-09", "entries": 2, "kcal": 1500, "protein": 70.5, "fat": 0.0,
            "carbs": 0.0, "goal": {"effective_from": "2026-11-09", "kcal": 2000,
                                   "protein": 0.0, "fat": 0.0, "carbs": 0.0, "weight": None},
        }])
        self.assertFalse(page["more"])
        self.assertEqual(self.req("GET", "/api/history?limit=x")[0], 400)

    # --- export --------------------------------------------------------------------------

    def test_export_csv(self):
        t = "2026-11-{:02d}T{}:00.000Z".format
        self.add("2026-11-08", "Outside", 999, created_at=t(8, "07:00"))
        self.add("2026-11-09", "First", 100, 10, 5, 20, amount=200,
                 created_at=t(9, "08:00"))
        self.add("2026-11-09", 'Chicken, "wrap"', 540, 38, 21, 48,
                 created_at=t(9, "09:00"))
        self.add("2026-11-10", "Middle", 250, created_at=t(10, "12:00"))
        self.add("2026-11-11", "Last", 300, created_at=t(11, "18:00"))
        self.add("2026-11-12", "Outside", 999, created_at=t(12, "07:00"))

        status, payload, r = self.req(
            "GET", "/api/export.csv?from=2026-11-09&to=2026-11-11")
        self.assertEqual(status, 200)
        self.assertEqual(r.getheader("Content-Type"), "text/csv; charset=utf-8")
        self.assertIn('attachment; filename="kcal-export.csv"',
                      r.getheader("Content-Disposition"))
        rows = list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig"))))
        self.assertEqual([row["name"] for row in rows],
                         ["First", 'Chicken, "wrap"', "Middle", "Last"])  # both days included
        self.assertEqual(rows[0], {
            "id": rows[0]["id"], "day": "2026-11-09", "name": "First",
            "kcal": "100", "protein": "10.0", "fat": "5.0", "carbs": "20.0",
            "amount": "200.0", "unit": "g", "basis": "total",
            "created_at": "2026-11-09T08:00:00.000Z",
        })
        self.assertEqual((rows[-1]["day"], rows[-1]["kcal"]), ("2026-11-11", "300"))

        _, payload, _ = self.req(
            "GET", "/api/export.csv?from=2026-11-09&to=2026-11-09")
        self.assertEqual(payload.decode("utf-8-sig").splitlines(),
                         ["id,day,name,kcal,protein,fat,carbs,amount,unit,basis,created_at",
                          f"{rows[0]['id']},2026-11-09,First,100,10.0,5.0,20.0,200.0,g,total,"
                          "2026-11-09T08:00:00.000Z",
                          f'{rows[1]["id"]},2026-11-09,"Chicken, ""wrap""",540,38.0,21.0,48.0,,,'
                          "total,2026-11-09T09:00:00.000Z"])
        # an empty range still has the header, and only GET is allowed
        _, payload, _ = self.req(
            "GET", "/api/export.csv?from=2026-12-01&to=2026-12-02")
        self.assertEqual(payload.decode("utf-8-sig").splitlines(),
                         ["id,day,name,kcal,protein,fat,carbs,amount,unit,basis,created_at"])
        self.assertEqual(self.req("POST", "/api/export.csv", {})[0], 405)

        for path in ["/api/export.csv?from=2026-02-30&to=2026-11-11",
                     "/api/export.csv?from=2026-11-09&to=yesterday",
                     "/api/export.csv?from=2026-11-11&to=2026-11-09",
                     "/api/export.csv?to=2026-11-11",
                     "/api/export.csv?from=2026-11-09",
                     "/api/export.csv"]:
            self.assertEqual(self.req("GET", path)[0], 400, path)

        self.set("PASSWORD", "hunter2")
        self.assertEqual(self.req("GET",
                                  "/api/export.csv?from=2026-11-09&to=2026-11-11")[0], 401)
        cookie = {"Cookie": self.sign_in("hunter2")}
        status, payload, _ = self.req(
            "GET", "/api/export.csv?from=2026-11-09&to=2026-11-11", headers=cookie)
        self.assertEqual((status, len(payload.decode("utf-8-sig").splitlines())), (200, 5))

    def test_export_csv_in_a_spreadsheet(self):
        day = "/api/export.csv?from=2026-11-09&to=2026-11-09"
        # accents: Excel takes a file without the mark in front for another encoding
        self.add("2026-11-09", "Varškė", 100)
        _, payload, r = self.req("GET", day)
        self.assertTrue(payload.startswith(b"\xef\xbb\xbfid,day,"), payload)
        self.assertEqual(int(r.getheader("Content-Length")), len(payload))

        # a name can't be a formula; only the file has the ', not the log
        names = ['=HYPERLINK("http://example.com","Milk")', "+1", "-5% fat milk", "@SUM(1)"]
        for name in names:
            self.add("2026-11-09", name, 1)
        self.add("2026-11-09", "", 1)
        self.add("2026-11-09", "Milk = 2-3 @ +1", 1)

        # totals worked out from per values: every digit that counts, and no float noise
        status, milk, _ = self.req("POST", "/api/entries", {
            "day": "2026-11-09", "name": "Milk", "amount": 33.33, "unit": "ml",
            "per": {"kcal": 47.7, "protein": 3.3, "fat": 1.7, "carbs": 4.9},
        })
        self.assertEqual(status, 201, milk)

        _, payload, _ = self.req("GET", day)
        rows = list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig"))))
        self.assertEqual([row["name"] for row in rows],
                         ["Varškė", *("'" + n for n in names), "", "Milk = 2-3 @ +1", "Milk"])
        self.assertEqual([rows[-1][k] for k in ("kcal", "protein", "fat", "carbs", "amount")],
                         ["15.89841", "1.09989", "0.56661", "1.63317", "33.33"])
        _, view, _ = self.req("GET", "/api/day/2026-11-09")
        self.assertEqual([e["name"] for e in view["entries"]][1:5], names)

    # --- copying entries ----------------------------------------------------------------

    def test_copy_entries(self):
        t = "2026-11-16T{}:00.000Z".format
        potatoes = self.add("2026-11-16", "Potatoes", 0, amount=250, per={"kcal": 80, "carbs": 17},
                            created_at=t("12:06"))
        salmon = self.add("2026-11-16", "Salmon", 300, 30, 20, 0, amount=150,
                          created_at=t("12:05"))
        butter = self.add("2026-11-16", "Butter", 0, amount=1, unit="tsp", per={"kcal": 35, "fat": 4},
                          created_at=t("12:07"))
        self.add("2026-11-17", "Coffee", 5)

        # ids in any order; copies keep the order they were logged in, after the day's own
        status, data, _ = self.req("POST", "/api/entries/copy", {
            "day": "2026-11-17", "ids": [butter["id"], potatoes["id"], salmon["id"]],
        })
        self.assertEqual(status, 201, data)
        self.assertEqual([e["name"] for e in data["entries"]], ["Salmon", "Potatoes", "Butter"])
        _, day, _ = self.req("GET", "/api/day/2026-11-17")
        self.assertEqual([e["name"] for e in day["entries"]],
                         ["Coffee", "Salmon", "Potatoes", "Butter"])
        copy = day["entries"][2]
        self.assertEqual((copy["amount"], copy["unit"], copy["basis"], copy["per"]["kcal"]),
                         (250, "g", "per", 80))
        self.assertAlmostEqual(copy["kcal"], potatoes["kcal"])
        self.assertEqual((day["entries"][3]["unit"], day["entries"][3]["per"]["fat"]), ("tsp", 4))
        self.assertAlmostEqual(day["totals"]["kcal"], 5 + 300 + 200 + 35)
        # the originals are untouched
        _, old, _ = self.req("GET", "/api/day/2026-11-16")
        self.assertEqual(len(old["entries"]), 3)

        # all or nothing
        status, data, _ = self.req("POST", "/api/entries/copy", {
            "day": "2026-11-18", "ids": [potatoes["id"], 99999],
        })
        self.assertEqual((status, data["error"]), (404, "no such entry: 99999"))
        self.assertEqual(self.req("GET", "/api/day/2026-11-18")[1]["entries"], [])
        for bad in [{"day": "2026-11-18", "ids": []},
                    {"day": "2026-11-18", "ids": [potatoes["id"], potatoes["id"]]},
                    {"day": "2026-11-18", "ids": ["1"]},
                    {"day": "2026-11-18", "ids": [True]},
                    {"day": "2026-11-18", "ids": list(range(1, 102))},
                    {"day": "18.11.2026", "ids": [potatoes["id"]]},
                    {"ids": [potatoes["id"]]}]:
            self.assertEqual(self.req("POST", "/api/entries/copy", bad)[0], 400, bad)
        self.assertEqual(self.req("GET", "/api/entries/copy")[0], 405)

    # --- weight -------------------------------------------------------------------------

    def test_weight(self):
        _, day, _ = self.req("GET", "/api/day/2026-11-16")
        self.assertEqual((day["weight"], day["weight_before"]), (None, None))

        status, data, _ = self.req("PUT", "/api/weight/2026-11-14", {"kg": "75,464"})
        self.assertEqual((status, data), (200, {"weight": {"day": "2026-11-14", "kg": 75.46}}))
        self.req("PUT", "/api/weight/2026-11-16", {"kg": 75.1})
        self.req("PUT", "/api/weight/2026-11-16", {"kg": 74.9})  # a second weigh-in replaces it
        _, day, _ = self.req("GET", "/api/day/2026-11-16")
        self.assertEqual(day["weight"], {"day": "2026-11-16", "kg": 74.9})
        self.assertEqual(day["weight_before"], {"day": "2026-11-14", "kg": 75.46})
        _, day, _ = self.req("GET", "/api/day/2026-11-20")
        self.assertEqual((day["weight"], day["weight_before"]["kg"]), (None, 74.9))

        self.req("PUT", "/api/weight/2026-11-01", {"kg": 77})
        _, data, _ = self.req("GET", "/api/weights?from=2026-11-10")
        self.assertEqual([w["day"] for w in data["weights"]], ["2026-11-14", "2026-11-16"])
        _, data, _ = self.req("GET", "/api/weights?to=2026-11-14")
        self.assertEqual([w["kg"] for w in data["weights"]], [77, 75.46])
        self.assertEqual(len(self.req("GET", "/api/weights")[1]["weights"]), 3)

        status, data, _ = self.req("DELETE", "/api/weight/2026-11-16")
        self.assertEqual((status, data["weight"]["kg"]), (200, 74.9))
        self.assertEqual(self.req("DELETE", "/api/weight/2026-11-16")[0], 404)
        self.assertIsNone(self.req("GET", "/api/day/2026-11-16")[1]["weight"])

        for bad in [{"kg": 19.9}, {"kg": 400.1}, {"kg": "x"}, {"kg": ""}, {}, {"kg": -70}]:
            status, data, _ = self.req("PUT", "/api/weight/2026-11-16", bad)
            self.assertEqual(status, 400, bad)
        self.assertEqual(self.req("PUT", "/api/weight/2026-11-16", {"kg": 401})[1]["error"],
                         "weight must be between 20 and 400")
        self.assertEqual(self.req("PUT", "/api/weight/2026-13-01", {"kg": 72})[0], 400)
        self.assertEqual(self.req("GET", "/api/weights?from=yesterday")[0], 400)

    def test_pounds_come_back(self):
        # every 0.1 lb the page takes is the same again after a trip through the database
        conn = server.connect()
        self.addCleanup(conn.close)
        conn.execute("BEGIN")
        for tenths in range(450, 8801):
            kg = server.set_weight(conn, "2026-11-14", {"kg": tenths / 10 * 0.45359237})["kg"]
            self.assertEqual(round(kg / 0.45359237, 1), tenths / 10)
        conn.execute("ROLLBACK")

    def test_weeks(self):
        self.req("PUT", "/api/goal", {"from": "2026-11-01", "kcal": 2000, "protein": 110})
        self.req("PUT", "/api/goal", {"from": "2026-11-15", "kcal": 1800, "protein": 140})
        # week of Mon 9 Nov: two days logged, two weigh-ins
        self.add("2026-11-11", "a", 1800, 100)
        self.add("2026-11-13", "b", 2200, 60, 10, 200)
        self.req("PUT", "/api/weight/2026-11-10", {"kg": 76.0})
        self.req("PUT", "/api/weight/2026-11-14", {"kg": 75.0})
        # week of Mon 16 Nov: today (Wed 18) doesn't count yet; a weigh-in on an empty day
        self.add("2026-11-16", "c", 1900, 130)
        self.add("2026-11-17", "d", 1700, 110)
        self.add("2026-11-18", "e", 400)
        self.req("PUT", "/api/weight/2026-11-19", {"kg": 74.6})
        # week of Mon 26 Oct: a weigh-in only
        self.req("PUT", "/api/weight/2026-10-27", {"kg": 77.2})

        status, data, _ = self.req("GET", "/api/weeks?today=2026-11-18")
        self.assertEqual(status, 200)
        self.assertFalse(data["more"])
        this, last, oct26 = data["weeks"]
        self.assertEqual((this["start"], this["end"]), ("2026-11-16", "2026-11-22"))
        self.assertEqual([d["day"] for d in this["days"]],
                         ["2026-11-19", "2026-11-18", "2026-11-17", "2026-11-16"])
        self.assertEqual(this["days"][0], {
            "day": "2026-11-19", "entries": 0, "kcal": 0.0, "protein": 0.0, "fat": 0.0,
            "carbs": 0.0, "goal": {"effective_from": "2026-11-15", "kcal": 1800,
                                   "protein": 140.0, "fat": 0.0, "carbs": 0.0, "weight": None},
            "weight": 74.6,
        })
        self.assertEqual(this["logged"], 2)
        self.assertEqual(this["avg"], {"kcal": 1800.0, "protein": 120.0, "fat": 0.0, "carbs": 0.0})
        self.assertEqual(this["goal"]["kcal"], 1800)
        self.assertEqual(this["weight"], {"avg": 74.6, "n": 1, "change": -0.9})

        self.assertEqual(last["start"], "2026-11-09")
        self.assertEqual(last["avg"], {"kcal": 2000.0, "protein": 80.0, "fat": 5.0, "carbs": 100.0})
        self.assertEqual(last["weight"], {"avg": 75.5, "n": 2, "change": -1.7})
        self.assertEqual((oct26["logged"], oct26["avg"], oct26["goal"]), (0, None, None))
        self.assertEqual(oct26["weight"], {"avg": 77.2, "n": 1, "change": None})

        # without today every logged day counts
        _, data, _ = self.req("GET", "/api/weeks")
        self.assertEqual((data["weeks"][0]["logged"], data["weeks"][0]["avg"]["kcal"]),
                         (3, 1333.3))

        # pages: before = the oldest start shown; change still compares with older weeks
        _, page, _ = self.req("GET", "/api/weeks?today=2026-11-18&limit=1")
        self.assertEqual(([w["start"] for w in page["weeks"]], page["more"]),
                         (["2026-11-16"], True))
        _, page, _ = self.req("GET", "/api/weeks?today=2026-11-18&limit=1&before=2026-11-16")
        self.assertEqual(([w["start"] for w in page["weeks"]], page["more"]),
                         (["2026-11-09"], True))
        self.assertEqual(page["weeks"][0]["weight"]["change"], -1.7)
        _, page, _ = self.req("GET", "/api/weeks?before=2026-11-09")
        self.assertEqual(([w["start"] for w in page["weeks"]], page["more"]),
                         (["2026-10-26"], False))
        _, empty, _ = self.req("GET", "/api/weeks?before=2026-10-26")
        self.assertEqual(empty, {"weeks": [], "more": False})
        self.assertEqual(self.req("GET", "/api/weeks?today=today")[0], 400)

    def test_migration_from_v4(self):
        # a version 4 database has no weights table; starting the new version adds it
        path = os.path.join(self.tmp.name, "v4.db")
        conn = sqlite3.connect(path)
        conn.executescript(server.SCHEMA.split("CREATE TABLE IF NOT EXISTS weights")[0])
        conn.execute("PRAGMA user_version = 4")
        conn.close()
        server.DB_PATH = path
        server.init_db()
        conn = sqlite3.connect(path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], server.SCHEMA_VERSION)
        conn.close()
        self.assertEqual(self.req("PUT", "/api/weight/2026-11-17", {"kg": 82})[0], 200)

    # --- access -------------------------------------------------------------------------

    def test_config(self):
        status, data, _ = self.req("GET", "/api/config")
        self.assertEqual((status, data), (200, {
            "version": server.VERSION, "repo": server.REPO_URL, "login": False,
            "signed_in": True, "photos": True, "photos_local": False,
            "units": "metric"}))
        saved = server.VISION_URL
        try:
            server.VISION_URL = ""
            self.assertFalse(self.req("GET", "/api/config")[1]["photos"])
        finally:
            server.VISION_URL = saved

    def test_units(self):
        def units():
            return self.req("GET", "/api/config")[1]["units"]
        for choice in ("imperial", "metric", "imperial"):
            self.assertEqual(self.req("PUT", "/api/settings", {"units": choice})[:2], (200, {"units": choice}))
            self.assertEqual(units(), choice)
        for bad in [{}, {"units": None}, {"units": "stone"}, {"units": ["metric"]}, {"session_secret": "x"}]:
            status, data, _ = self.req("PUT", "/api/settings", bad)
            self.assertEqual((status, data["error"]), (400, "units must be metric or imperial"), bad)
        self.assertEqual(units(), "imperial")
        self.assertEqual(self.req("GET", "/api/settings")[0], 405)
        self.set("PASSWORD", "hunter2")
        self.assertIsNone(units())  # nobody is signed in

    def test_ounces(self):
        # values "per" are for one ounce, which weighs the same whatever the food
        status, entry, _ = self.req("POST", "/api/entries", {
            "day": "2026-11-14", "name": "Chicken", "amount": 4, "unit": "oz", "per": {"kcal": 46.8, "protein": 8.8}})
        self.assertEqual((status, entry["unit"], round(entry["kcal"], 1), entry["per"]["kcal"]), (201, "oz", 187.2, 46.8))
        _, entry, _ = self.req("POST", "/api/entries", {
            "day": "2026-11-14", "name": "Milk", "amount": 8, "unit": "fl oz", "kcal": 118.4})
        self.assertEqual((entry["basis"], entry["per"]["kcal"]), ("total", 14.8))
        product = {"name": "Oats", "per": {"kcal": 372}, "portions": {"oz": 28.3}}
        status, data, _ = self.req("PUT", f"/api/barcode/{fake_off.JELLIES}", product)
        self.assertEqual((status, data["error"]),
                         (400, "portions are for pc, tsp, tbsp, cup, slice, serving"))

    def test_host_names(self):
        ok = ["localhost:8091", "myserver:8091", "kcal.example.net:8091",
              "KCAL.example.net.", "192.168.1.20:8091", "[fd7a:115c:a1e0::1]:8091"]
        for host in ok:
            self.assertEqual(self.req("GET", "/healthz", headers={"Host": host})[0], 200, host)
        for host in ["evil.example", "evil.example:8091", "myserver.evil.example"]:
            self.assertEqual(self.req("GET", "/api/foods", headers={"Host": host})[0], 403, host)
        # a list of names counts with a password too
        self.set("PASSWORD", "hunter2")
        self.assertEqual(self.req("GET", "/", headers={"Host": "kcal.example.net"})[0], 200)
        self.assertEqual(self.req("GET", "/", headers={"Host": "evil.example"})[0], 403)

    def test_default_host_names(self):
        self.set("HOSTS", set())
        for host in ["localhost:8091", "myserver", "my_server-2:80", "nas.local", "kcal.lan:8091",
                     "kcal.home.arpa", "a.b.internal", "Box.Tail1234.ts.net.", "10.0.0.5:8091",
                     "[fe80::1]:8091", "[::1]"]:
            self.assertEqual(self.req("GET", "/", headers={"Host": host})[0], 200, host)
        for host in ["evil.example", "kcal.example.net:8091", "local.evil.example", "ts.net.example",
                     "evillocal.example", "", ".local", "a b", "x:y:z"]:
            self.assertEqual(self.req("GET", "/", headers={"Host": host})[0], 403, host)

        # the answer names the setting and the name to put there, as text and never as markup
        _, page, r = self.req("GET", "/", headers={"Host": "kcal.example.net:8091"})
        self.assertIn(b"ALLOW_HOSTS=kcal.example.net ", page)
        self.assertEqual(r.reason, "Forbidden")
        _, page, _ = self.req("GET", "/", headers={"Host": "<script>alert(1)</script>.example"})
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;.example", page)
        self.assertNotIn(b"<script", page)

        # with a password any name will do
        self.set("PASSWORD", "hunter2")
        self.assertEqual(self.req("GET", "/", headers={"Host": "kcal.example.net"})[0], 200)
        self.assertEqual(self.req("GET", "/api/foods", headers={"Host": "evil.example"})[0], 401)

    def test_client_addresses(self):
        for ip in ["127.0.0.1", "::1", "10.1.2.3", "172.16.0.1", "172.31.255.1", "192.168.1.20",
                   "100.64.0.1", "100.127.1.1", "::ffff:192.168.1.20", "fd12:3456::1",
                   "fd7a:115c:a1e0::5", "fe80::1%eth0"]:
            self.assertTrue(server.allowed(ip), ip)
        for ip in ["8.8.8.8", "172.32.0.1", "192.169.0.1", "100.128.0.1", "100.63.0.1",
                   "2001:db8::1", "::ffff:8.8.8.8", "169.254.1.1"]:
            self.assertFalse(server.allowed(ip), ip)

        self.set("ALLOW", [ipaddress.ip_network("192.168.1.0/24")])
        for path in ["/", "/healthz", "/api/config", "/api/foods"]:
            status, page, _ = self.req("GET", path)
            self.assertEqual(status, 403, path)
            self.assertIn(b"kcal doesn't answer 127.0.0.1,", page)
            self.assertIn(b"ALLOW_NETS", page)

    # --- login --------------------------------------------------------------------------

    def test_login_off(self):
        # no password: nothing asks for one, and signing in or out changes nothing
        for path, body in [("login", {"password": "x"}), ("login", {}), ("logout", {})]:
            status, data, r = self.req("POST", f"/api/{path}", body)
            self.assertEqual((status, data), (200, {"signed_in": True}), path)
            if path == "login":
                self.assertIsNone(r.getheader("Set-Cookie"))
        self.assertEqual(self.req("GET", "/api/day/2026-11-11")[0], 200)

    def test_login(self):
        self.set("PASSWORD", "slaptažodis 🥝")
        config = self.req("GET", "/api/config")[1]
        self.assertEqual((config["login"], config["signed_in"]), (True, False))
        for body, status, error in [
            ({"password": "slaptazodis"}, 401, "wrong password"),
            ({"password": "\ud800"}, 401, "wrong password"),
            ({"password": ""}, 400, "password is required"),
            ({"password": 5}, 400, "password is required"), ({}, 400, "password is required"),
        ]:
            got, data, r = self.req("POST", "/api/login", body)
            self.assertEqual((got, data), (status, {"error": error}))
            self.assertIsNone(r.getheader("Set-Cookie"))

        status, data, r = self.req("POST", "/api/login", {"password": "slaptažodis 🥝"})
        self.assertEqual((status, data), (200, {"signed_in": True}))
        cookie, *flags = r.getheader("Set-Cookie").split("; ")
        self.assertEqual(flags, ["Max-Age=7776000", "Path=/", "HttpOnly", "SameSite=Lax"])
        signed = {"Cookie": cookie}
        config = self.req("GET", "/api/config", headers=signed)[1]
        self.assertEqual((config["login"], config["signed_in"]), (True, True))
        status, entry, _ = self.req("POST", "/api/entries", {"day": "2026-11-11", "kcal": 5}, signed)
        self.assertEqual(status, 201)
        # other apps on the same host put their cookies next to ours, some of them odd
        crowd = {"Cookie": f'a={{"x": 1}}; {cookie.split("=")[0]}=old; b; {cookie}; c="'}
        self.assertEqual(self.req("GET", "/api/day/2026-11-11", headers=crowd)[1]["entries"], [entry])

        status, data, r = self.req("POST", "/api/logout", {}, signed)
        self.assertEqual((status, data), (200, {"signed_in": False}))
        self.assertTrue(r.getheader("Set-Cookie").startswith(f"{cookie.split('=')[0]}=; Max-Age=0;"))
        # another site can't sign you out: a form can't send JSON
        self.assertEqual(self.req("POST", "/api/logout", raw=b"x=1", headers={
            "Content-Type": "application/x-www-form-urlencoded"})[0], 415)
        self.assertEqual(self.req("GET", "/api/login", headers=signed)[0], 405)

    def test_login_over_https(self):
        self.set("PASSWORD", "hunter2")
        plain = self.sign_in("hunter2")
        for proto in ["https", "https, http"]:
            _, _, r = self.req("POST", "/api/login", {"password": "hunter2"},
                               {"X-Forwarded-Proto": proto})
            self.assertTrue(r.getheader("Set-Cookie").endswith("; SameSite=Lax; Secure"), proto)
        # a name of its own, so the browser lets you sign in at the http address as well
        secure = r.getheader("Set-Cookie").split(";")[0]
        self.assertEqual(secure.split("=")[0], "__Host-" + plain.split("=")[0])
        self.assertEqual(self.req("GET", "/api/foods", headers={"Cookie": secure})[0], 200)
        _, _, r = self.req("POST", "/api/logout", {}, {"X-Forwarded-Proto": "https"})
        self.assertEqual(sorted(c.split(";")[0] for c in r.headers.get_all("Set-Cookie")),
                         sorted([plain.split("=")[0] + "=", secure.split("=")[0] + "="]))

    def test_every_call_needs_a_session(self):
        entry = self.add("2026-11-11", "Skyr", 120)
        self.set("PASSWORD", "hunter2")
        # every endpoint the server documents, so a new one is covered as soon as it's described
        calls = re.findall(r"^  (GET|POST|PUT|PATCH|DELETE) +(/api/\S*)", server.__doc__, re.M)
        self.assertGreater(len(calls), 18)
        open_calls = [("GET", "/api/config"), ("POST", "/api/login"), ("POST", "/api/logout")]
        for call in open_calls:
            self.assertIn(call, calls)
        for method, path in calls + [("GET", "/api/nope"), ("GET", "/api/login"), ("PUT", "/api/config")]:
            if (method, path) in open_calls:
                continue
            path = path.replace("<date>", "2026-11-11").replace("<id>", str(entry["id"]))
            path = path.replace("<code>", fake_off.JELLIES).replace("<n>", "5").replace("<text>", "s")
            self.assertNotIn("<", path)
            for headers in [{}, {"Cookie": "kcal=1"}]:
                body = None if method in ("GET", "DELETE") else {"day": "2026-11-11", "kcal": 9}
                status, data, _ = self.req(method, path, body, headers)
                self.assertEqual((status, data), (401, {"error": "sign in first"}), (method, path))
        for path in ["/", "/app.js", "/app.css", "/healthz"]:
            self.assertEqual(self.req("GET", path)[0], 200, path)
        server.PASSWORD = ""
        self.assertEqual(self.req("GET", "/api/day/2026-11-11")[1]["entries"], [entry])

        # a photo that is still being sent gets the answer, and the connection lives on
        server.PASSWORD = "hunter2"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        for _ in range(2):
            conn.request("POST", "/api/photo", body=b"x" * 3_000_000)
            r = conn.getresponse()
            self.assertEqual((r.status, json.loads(r.read())), (401, {"error": "sign in first"}))
        conn.close()

    def test_bad_sessions(self):
        self.set("PASSWORD", "hunter2")
        cookie = self.sign_in("hunter2")
        name, token = cookie.split("=")
        expires, signature = token.split(".")
        get = lambda c: self.req("GET", "/api/foods", headers={"Cookie": c})[0]
        self.assertEqual(get(cookie), 200)
        flipped = signature[:-1] + ("0" if signature[-1] != "0" else "1")
        for bad in [f"{int(expires) + 1}.{signature}", f"{expires}.{flipped}", f"{expires}.",
                    f"{expires}.{signature}0", f".{signature}", signature, f"-1.{signature}",
                    f"{expires} .{signature}", f"0{expires}.{signature}", ""]:
            self.assertEqual(get(f"{name}={bad}"), 401, bad)
        self.assertEqual(get(f"other={token}"), 401)

        now = time.time()
        with mock.patch.object(server.time, "time", lambda: now + 89 * 86400):
            self.assertEqual(get(cookie), 200)
        with mock.patch.object(server.time, "time", lambda: now + 91 * 86400):
            self.assertEqual(get(cookie), 401)

        # another database has another secret, and another cookie name
        server.DB_PATH += ".other.db"
        server.init_db()
        self.assertEqual(get(cookie), 401)
        self.assertNotEqual(self.sign_in("hunter2").split("=")[0], name)

    def test_password_change(self):
        self.set("PASSWORD", "hunter2")
        cookie = {"Cookie": self.sign_in("hunter2")}
        server.init_db()  # a restart keeps the secret
        self.assertEqual(self.req("GET", "/api/foods", headers=cookie)[0], 200)
        server.PASSWORD = "hunter3"
        self.assertEqual(self.req("GET", "/api/foods", headers=cookie)[0], 401)
        self.assertFalse(self.req("GET", "/api/config", headers=cookie)[1]["signed_in"])
        self.sign_in("hunter3")
        # only the secret is kept, never the password
        conn = sqlite3.connect(server.DB_PATH)
        self.assertEqual([k for k, _ in conn.execute("SELECT * FROM settings")], ["session_secret"])
        self.assertFalse([line for line in conn.iterdump() if "hunter" in line])
        conn.close()

    def test_password_guessing(self):
        self.set("PASSWORD", "hunter2")
        cookie = {"Cookie": self.sign_in("hunter2")}

        def guess(password, address=""):
            status, data, _ = self.req("POST", "/api/login", {"password": password},
                                       {"X-Forwarded-For": address} if address else {})
            return status, data.get("error")

        def later(seconds):
            for who in server.tries:
                server.tries[who] -= seconds

        # typing it wrong a few times costs nothing; then even the right one waits a few seconds
        self.assertEqual([guess("x")[0] for _ in range(5)], [401] * 5)
        self.assertEqual(guess("x"), (429, "too many wrong passwords, try again in 10 seconds"))
        self.assertEqual(guess("hunter2")[0], 429)
        self.assertEqual(self.req("GET", "/api/foods", headers=cookie)[0], 200)
        later(9.5)
        self.assertEqual(guess("hunter2"), (429, "too many wrong passwords, try again in 1 second"))
        later(0.6)
        self.assertEqual(guess("hunter2")[0], 200)

        # behind a proxy: someone guessing doesn't hold up the owner, whatever they put in front
        later(1000)
        self.assertEqual([guess("x", f"10.9.9.{i}, 203.0.113.9")[0] for i in range(6)], [401] * 5 + [429])
        self.assertEqual(guess("hunter2", "203.0.113.20")[0], 200)

        # made-up addresses run into the limit for everyone, which passes in seconds
        later(1000)
        self.assertEqual([guess("x", f"10.9.9.{i}")[0] for i in range(22)], [401] * 20 + [429] * 2)
        self.assertEqual(guess("hunter2"), (429, "too many wrong passwords, try again in 2 seconds"))
        self.assertLessEqual(len(server.tries), 21)
        later(2)
        self.assertEqual(guess("hunter2")[0], 200)
        later(1000)
        self.assertEqual(guess("x")[0], 401)
        self.assertEqual(len(server.tries), 2)  # what's over is forgotten

    def test_unread_bodies(self):
        # what follows a body nobody read must never run as the next request
        entry = self.add("2026-11-11", "Skyr", 120)
        hidden = f"DELETE /api/entries/{entry['id']} HTTP/1.1\r\nHost: localhost\r\n\r\n"
        for head, status in [
            (f"GET / HTTP/1.1\r\nHost: localhost\r\nContent-Length: {len(hidden)}", "200"),
            (f"GET /healthz HTTP/1.1\r\nHost: localhost\r\nContent-Length: {len(hidden)}", "200"),
            (f"GET /api/config HTTP/1.1\r\nHost: localhost\r\nContent-Length: {len(hidden)}", "200"),
            ("POST /api/login HTTP/1.1\r\nHost: localhost\r\nTransfer-Encoding: chunked", "411"),
        ]:
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s:
                s.sendall(f"{head}\r\n\r\n{hidden}".encode())
                answer = b""
                with contextlib.suppress(ConnectionResetError):
                    while chunk := s.recv(65536):
                        answer += chunk
            self.assertTrue(answer.startswith(f"HTTP/1.1 {status}".encode()), head)
            self.assertEqual(answer.count(b"HTTP/1.1 "), 1, head)
        self.assertEqual(self.req("GET", "/api/day/2026-11-11")[1]["entries"], [entry])

    def test_real_process(self):
        # the settings as they come from the environment, and a real restart
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = {k: v for k, v in os.environ.items() if k not in ("ALLOW_NETS", "ALLOW_HOSTS")}
        env |= {"PORT": str(port), "BIND": "127.0.0.1", "DB_PATH": os.path.join(self.tmp.name, "p.db")}

        @contextlib.contextmanager
        def running(**settings):
            proc = subprocess.Popen([sys.executable, server.__file__], env=env | settings, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            saved, self.port = self.port, port
            out = [next(line for line in proc.stdout if " port " in line)]  # it listens now
            try:
                yield out
            finally:
                self.port = saved
                proc.terminate()
                out.append(proc.stdout.read())
                proc.stdout.close()
                proc.wait(timeout=10)

        with running(KCAL_PASSWORD="", ALLOW_NETS="", ALLOW_HOSTS="") as out:
            self.assertEqual(self.req("GET", "/api/foods")[0], 200)
            self.assertEqual(self.req("GET", "/", headers={"Host": "kcal.example.net"})[0], 403)
        self.assertIn("192.168.0.0/16", out[0])
        self.assertIn("no password is set, so anyone who can reach this port can read and change", out[1])
        with running(KCAL_PASSWORD="hunter2") as out:
            self.assertEqual(self.req("GET", "/api/foods")[0], 401)
            self.assertEqual(self.req("GET", "/", headers={"Host": "kcal.example.net"})[0], 200)
            self.assertEqual(self.req("POST", "/api/login", {"password": "hunter1"})[0], 401)
            cookie = {"Cookie": self.sign_in("hunter2")}
        self.assertNotIn("no password", "".join(out))
        self.assertNotIn("hunter", "".join(out))
        with running(KCAL_PASSWORD="hunter2", ALLOW_HOSTS="https.example, Kcal.example.net:8091"):
            self.assertEqual(self.req("GET", "/api/foods", headers=cookie)[0], 200)
            self.assertEqual(self.req("GET", "/", headers={"Host": "kcal.example.net"})[0], 200)
            self.assertEqual(self.req("GET", "/", headers={"Host": "myserver"})[0], 403)
        with running(KCAL_PASSWORD="hunter3", ALLOW_NETS="127.0.0.1/8"):
            self.assertEqual(self.req("GET", "/api/foods", headers=cookie)[0], 401)
        with running(ALLOW_HOSTS="https://kcal.example.net/, http://other.example.net:8091"):
            for host, status in [("kcal.example.net", 200), ("other.example.net", 200), ("https", 403)]:
                self.assertEqual(self.req("GET", "/", headers={"Host": host})[0], status, host)
        # the example from the README isn't a password
        out = subprocess.run([sys.executable, server.__file__], env=env | {"KCAL_PASSWORD": "choose one"},
                             text=True, capture_output=True, timeout=10)
        self.assertEqual(out.returncode, 1)
        self.assertIn("replace 'choose one' in KCAL_PASSWORD", out.stderr)

    # --- static files -------------------------------------------------------------------

    def test_static_files(self):
        status, body, r = self.req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"<!doctype html>", body.lower())
        self.assertIn("frame-ancestors 'none'", r.getheader("Content-Security-Policy"))
        etag = r.getheader("ETag")
        self.assertEqual(self.req("GET", "/", headers={"If-None-Match": etag})[0], 304)
        for name in ["app.js", "app.css", "manifest.webmanifest", "icon.svg"]:
            self.assertEqual(self.req("GET", f"/{name}")[0], 200, name)
        for path in ["/../server.py", "/.hidden", "/static/app.js", "/nope.js", "/%2e%2e/server.py"]:
            self.assertEqual(self.req("GET", path)[0], 404, path)
        self.assertEqual(self.req("POST", "/", body={})[0], 405)


if __name__ == "__main__":
    unittest.main()
