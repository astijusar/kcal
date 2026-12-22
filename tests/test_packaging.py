"""Tests of what makes a stranger's first start work: the bundled food list, backup and restore,
settings, and the messages for a machine that isn't set up right. Run them with the API tests."""
import contextlib
import csv
import errno
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "tools")]
import import_usda  # noqa: E402
import server  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.db = self.dir / "kcal.db"
        patch = mock.patch.object(server, "DB_PATH", str(self.db))
        patch.start()
        self.addCleanup(patch.stop)

    def sql(self, query, args=(), db=None):
        with contextlib.closing(sqlite3.connect(db or self.db)) as conn, conn:
            return conn.execute(query, args).fetchall()

    def env(self, **settings):
        """The environment for a program of ours: only these settings, whatever the shell has."""
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT")}
        return {**keep, "DB_PATH": str(self.db), **settings}

    def run_app(self, *args, stdin=None, **settings):
        return subprocess.run([sys.executable, ROOT / "app" / args[0], *args[1:]], input=stdin,
                              capture_output=True, timeout=30, env=self.env(**settings))


class FoodListTest(Case):
    def load(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            server.load_usda()
        return out.getvalue()

    def search(self, text):
        with contextlib.closing(server.connect()) as conn:
            return server.db_foods(conn, text, 10, set())

    def test_first_start(self):
        server.init_db()
        self.assertRegex(self.load(), r"^kcal: loaded 7\d\d\d USDA foods in ")
        banana = next(f for f in self.search("banana") if f["name"] == "Bananas, raw")
        self.assertEqual(banana["per"], {"kcal": 89, "protein": 1.1, "fat": 0.3, "carbs": 22.8})
        self.assertEqual(banana["portions"], {"cup": 225, "pc": 118})
        # the second start leaves them alone
        before = self.sql("SELECT * FROM foods")
        self.assertEqual(self.load(), "")
        self.assertEqual(self.sql("SELECT * FROM foods"), before)

    def test_replaces_older_foods(self):
        """USDA foods from another file, or without a note of their file."""
        server.init_db()
        columns = "source, barcode, ref, name, folded, kcal, portions, updated_at"
        kept = [("mine", "4770000000019", None, "My banana", "my banana", 90, "{}", "x"),
                ("off", "4770000000026", None, "Banana chips", "banana chips", 519, "{}", "x")]
        old = [("usda", None, "173944", "Bananas, raw", "bananas, raw", 1, '{"pc": 118.0}', "x"),
               ("usda", None, "1", "No longer there", "no longer there", 1, "{}", "x")]
        for row in kept + old:
            self.sql(f"INSERT INTO foods ({columns}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", row)
        self.assertIn("loaded", self.load())
        self.assertEqual(self.sql(f"SELECT {columns} FROM foods WHERE source <> 'usda'"), kept)
        self.assertEqual(self.search("no longer"), [])
        self.assertEqual(self.sql("SELECT kcal FROM foods WHERE ref = '173944'"), [(89,)])
        count = self.sql("SELECT count(*) FROM foods")
        # an update that brings another file
        self.sql("UPDATE settings SET value = 'an older one' WHERE key = 'usda_foods'")
        self.assertIn("loaded", self.load())
        self.assertEqual(self.sql("SELECT count(*) FROM foods"), count)

    def test_a_bad_file_does_not_stop_the_app(self):
        server.init_db()
        self.sql("INSERT INTO foods (source, ref, name, folded, kcal, updated_at) "
                 "VALUES ('usda', '1', 'Old', 'old', 1, 'x')")
        good = server.USDA_FILE.read_bytes()
        for content in (None, b"", b"not gzip", good[:5000], good[:3000] + b"x" + good[3001:]):
            bad = self.dir / "bad.json.gz"
            bad.unlink(missing_ok=True)
            if content is not None:
                bad.write_bytes(content)
            with mock.patch.object(server, "USDA_FILE", bad):
                self.assertIn("couldn't load the USDA foods", self.load())
        self.assertEqual(self.sql("SELECT name FROM foods"), [("Old",)])

    def test_making_the_file(self):
        tables = {
            "food_category.csv": [["id", "code", "description"], ["3", "0300", "Baby Foods"],
                                  ["9", "0900", "Fruits and Fruit Juices"]],
            "food.csv": [["fdc_id", "data_type", "description", "food_category_id",
                          "publication_date"],
                         ["1", "sr_legacy_food", "Bananas, raw", "9", "2019-04-01"],
                         ["2", "sr_legacy_food", "Babyfood, bananas", "3", "2019-04-01"],
                         ["3", "sr_legacy_food", "Water, no energy listed", "9", "2019-04-01"],
                         ["4", "sr_legacy_food", "Eggs, whole, raw", "9", "2019-04-01"]],
            "food_nutrient.csv": [["id", "fdc_id", "nutrient_id", "amount"],
                                  ["1", "1", "1008", "89"], ["2", "1", "1003", "1.09"],
                                  ["3", "1", "1004", "0.33"], ["4", "1", "1005", "22.84"],
                                  ["5", "2", "1008", "91"], ["6", "4", "1008", "143"],
                                  ["7", "4", "1003", "12.56"], ["8", "1", "1062", "371"]],
            "food_portion.csv": [
                ["id", "fdc_id", "seq_num", "amount", "measure_unit_id", "portion_description",
                 "modifier", "gram_weight"],
                ["1", "1", "1", "1", "9999", "", "cup, mashed", "225"],
                ["2", "1", "2", "1", "9999", "", "cup, sliced", "150"],
                ["3", "1", "3", "1", "9999", "", "large (8\" to 8-7/8\" long)", "136"],
                ["4", "1", "4", "1", "9999", "", "medium (7\" to 7-7/8\" long)", "118"],
                ["5", "1", "5", "1", "9999", "", "oz", "28.35"],
                ["6", "4", "1", "2", "9999", "", "tbsp", "30"],
                ["7", "4", "2", "1", "9999", "", "medium slice", "12"],
                ["8", "4", "3", "0", "9999", "", "large", "50"]],
        }
        zip_path = self.dir / "sr_legacy.zip"
        with zipfile.ZipFile(zip_path, "w") as z:
            for name, rows in tables.items():
                out = io.StringIO()
                csv.writer(out).writerows(rows)
                z.writestr(f"FoodData_Central_sr_legacy_food_csv_2018-04/{name}", out.getvalue())

        made = [self.dir / "one.json.gz", self.dir / "two.json.gz"]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual([import_usda.main(zip_path, m) for m in made], [2, 2])
        self.assertEqual(made[0].read_bytes(), made[1].read_bytes())
        server.init_db()
        with mock.patch.object(server, "USDA_FILE", made[0]):
            self.load()
        [banana] = self.search("banana")  # not the baby food, not the one without kcal
        self.assertEqual((banana["name"], banana["source"]), ("Bananas, raw", "usda"))
        self.assertEqual(banana["per"], {"kcal": 89, "protein": 1.1, "fat": 0.3, "carbs": 22.8})
        self.assertEqual(banana["portions"], {"cup": 225, "pc": 118})  # first cup, medium piece
        [egg] = self.search("eggs")
        self.assertEqual(egg["portions"], {"tbsp": 15, "slice": 12})
        self.assertEqual(egg["per"], {"kcal": 143, "protein": 12.6, "fat": 0, "carbs": 0})


class BackupTest(Case):
    def fill(self, n):
        for i in range(n):
            self.sql("INSERT INTO entries (day, name, kcal, created_at) VALUES (?, ?, ?, ?)",
                     (f"2026-11-{i % 28 + 1:02d}", f"Food {i}", i, f"2026-11-11T08:00:{i:02d}.000Z"))

    def contents(self, db=None):
        return {t: self.sql(f"SELECT * FROM {t} ORDER BY 1", db=db)
                for t in ("entries", "weights", "goals", "foods")}

    def test_round_trip(self):
        server.init_db()
        self.fill(30)
        self.sql("INSERT INTO weights VALUES ('2026-11-11', 80.5, 'x')")
        self.sql("INSERT INTO goals VALUES ('2026-11-11', 2200, 160, 70, 230, 72)")
        # a connection held open keeps the newest entries in the -wal file, as a running app does
        with contextlib.closing(sqlite3.connect(self.db)) as live:
            live.execute("SELECT 1 FROM entries").fetchone()
            self.fill(1)
            self.assertGreater((self.dir / "kcal.db-wal").stat().st_size, 0)
            saved = self.run_app("backup.py", "save")
            self.assertEqual(saved.returncode, 0, saved.stderr)
            self.assertIn(b"backed up 31 entries, 1 weights, 1 goals", saved.stderr)
            before = self.contents()
            [secret] = self.sql("SELECT value FROM settings WHERE key = 'session_secret'")
            self.assertNotIn(secret[0].encode(), saved.stdout)  # it stays on the server
            backup = self.dir / "copy.db"
            backup.write_bytes(saved.stdout)
            self.assertEqual(self.contents(backup), before)

            self.sql("DELETE FROM entries WHERE id > 5")
            self.sql("UPDATE goals SET kcal = 1")
            wrong = self.contents()
            done = self.run_app("backup.py", "restore", stdin=saved.stdout)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(b"restored 31 entries, 1 weights, 1 goals", done.stderr)
            self.assertEqual(self.contents(), before)
            self.assertEqual(live.execute("SELECT count(*) FROM entries").fetchone(), (31,))
            self.assertEqual(self.sql("SELECT value FROM settings WHERE key = 'session_secret'"),
                             [secret])  # so phones stay signed in
        [kept] = self.dir.glob("before-restore-*.db")
        self.assertEqual(self.contents(kept), wrong)
        self.assertEqual([p.name for p in self.dir.glob(".*")], [])  # no temporary files left

    def test_restore_on_a_new_machine_from_an_old_version(self):
        old = self.dir / "old.db"
        with contextlib.closing(sqlite3.connect(old)) as conn:
            conn.executescript(server.SCHEMA.split("CREATE TABLE IF NOT EXISTS weights")[0])
            conn.execute("PRAGMA user_version = 4")
        done = self.run_app("backup.py", "restore", stdin=old.read_bytes())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.sql("PRAGMA user_version"), [(server.SCHEMA_VERSION,)])
        self.assertEqual(self.sql("SELECT * FROM weights"), [])
        self.assertEqual(self.sql("SELECT count(*) FROM settings"), [(1,)])
        self.assertEqual(list(self.dir.glob("before-restore-*")), [])

    def test_refuses_what_is_not_a_backup(self):
        server.init_db()
        self.fill(30)
        good = self.run_app("backup.py", "save").stdout
        other, newer = self.dir / "other.db", self.dir / "newer.db"
        self.sql("CREATE TABLE notes (id)", db=other)
        newer.write_bytes(good)
        self.sql(f"PRAGMA user_version = {server.SCHEMA_VERSION + 1}", db=newer)
        before = self.contents()
        for data, why in ((b"", b"isn't a complete"), (b"hello" * 999, b"isn't a complete"),
                          (good[:len(good) // 2], b"isn't a complete"),
                          (other.read_bytes(), b"isn't a complete"),
                          (newer.read_bytes(), b"newer kcal")):
            done = self.run_app("backup.py", "restore", stdin=data)
            self.assertEqual(done.returncode, 1)
            self.assertIn(why, done.stderr)
            self.assertNotIn(b"Traceback", done.stderr)
        self.assertEqual(self.contents(), before)
        self.assertEqual(sorted(p.name for p in self.dir.glob("[.b]*")), [])

    def test_nothing_to_back_up(self):
        done = self.run_app("backup.py", "save")
        self.assertEqual((done.returncode, done.stdout), (1, b""))
        self.assertIn(b"there is no database", done.stderr)


class StartTest(Case):
    def one_sentence(self, done):
        text = done.stderr.decode()
        self.assertEqual(done.returncode, 1, text)
        self.assertRegex(text, r"\Akcal: [^\n]+\n\Z")
        return text

    def test_language_setting(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import server; print(server.OFF_LANG)")
        for value, ok in (("", "en"), ("lt", "lt"), (" FR ", "fr"), ("english", None), ("e1", None),
                          ("en&x=1", None), ("ė1", None), ("en\n", "en")):
            done = subprocess.run([sys.executable, "-c", code, str(ROOT / "app")], timeout=30,
                                  capture_output=True, env=self.env(OFF_LANG=value))
            if ok:
                self.assertEqual(done.stdout.decode().strip(), ok, value)
            else:
                self.assertIn("two-letter language code", self.one_sentence(done))

    @unittest.skipIf(not hasattr(os, "getuid") or os.getuid() == 0, "root can write anywhere")
    def test_data_folder_not_writable(self):
        server.init_db()
        me = f"{os.getuid()}:{os.getgid()}"
        self.dir.chmod(0o500)
        try:
            text = self.one_sentence(self.run_app("server.py"))
            self.assertIn(f"can't write to {self.dir}", text)
            self.one_sentence(self.run_app("backup.py", "save"))
            text = self.one_sentence(self.run_app("server.py", DB_PATH=str(self.dir / "a" / "k.db")))
            self.assertIn("can't create the data folder", text)
        finally:
            self.dir.chmod(0o700)
        self.db.chmod(0o400)
        self.assertIn(f"can't write to {self.db}", self.one_sentence(self.run_app("server.py")))
        # someone else's folder, as when Docker made it
        text = self.one_sentence(self.run_app("server.py", DB_PATH="/usr/kcal.db"))
        self.assertIn("belongs to user 0:0", text)
        self.assertIn(f"sudo chown -R {me}", text)

    def test_no_ipv6(self):
        real = socket.socket.__init__

        def without_ipv6(sock, family=-1, *args, **kwargs):
            if family == socket.AF_INET6:
                raise OSError(errno.EAFNOSUPPORT, "Address family not supported by protocol")
            real(sock, family, *args, **kwargs)

        with mock.patch.object(server, "PORT", 0), \
                mock.patch.object(socket.socket, "__init__", without_ipv6):
            httpd = server.make_server()
            self.assertEqual(httpd.server_address[0], "0.0.0.0")
            httpd.server_close()
            with mock.patch.object(server, "BIND", "::1"), self.assertRaises(OSError):
                server.make_server()  # an address someone chose is not swapped for another

    def test_starts_from_nothing(self):
        """The program itself: an empty folder, then /healthz and a food search."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = self.env(DB_PATH=str(self.dir / "new" / "kcal.db"), PORT=str(port), BIND="127.0.0.1")
        app = subprocess.Popen([sys.executable, ROOT / "app" / "server.py"], env=env,
                               stdout=subprocess.PIPE, text=True)
        try:
            line = app.stdout.readline()
            self.assertIn("loaded 7", line)
            self.assertIn("on 127.0.0.1", app.stdout.readline())
            for _ in range(50):
                with contextlib.suppress(OSError):
                    with urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5) as r:
                        self.assertEqual(r.read(), b"ok\n")
                    break
                time.sleep(0.1)
            with urlopen(f"http://127.0.0.1:{port}/api/foods?q=banana", timeout=5) as r:
                self.assertTrue(json.loads(r.read())["db"])
        finally:
            app.terminate()
            self.assertEqual(app.wait(10), 0)
            app.stdout.close()


if __name__ == "__main__":
    unittest.main()
