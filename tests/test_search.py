"""Tests of the food search on the food list that comes with kcal: a person's everyday word finds
the everyday food. The database is made once and only read, but for the tests that add products."""
import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import server  # noqa: E402

# What a person types -> the food that must be among the first three. "..." stands for any ending.
EVERYDAY = {
    "egg": "Egg, whole, raw, fresh",
    "eggs": "Egg, whole, raw, fresh",
    "apple": "Apples, raw, with skin",
    "banana": "Bananas, raw",
    "milk": "Milk, whole, 3.25% milkfat, ...",
    "bread": "Bread, white, commercially prepared",
    "rice": "Rice, white, long-grain, regular, raw, enriched",
    "cooked rice": "Rice, white, long-grain, regular, enriched, cooked",
    "chicken": "Chicken, broilers or fryers, meat and skin, raw",
    "chicken breast": "Chicken, broiler or fryers, breast, skinless, boneless, meat only, raw",
    "beef": "Beef, ground, ...",
    "ground beef": "Beef, ground, ...",
    "pork": "Pork, ground, ...",
    "salmon": "Fish, salmon, pink, raw",
    "tuna": "Fish, tuna, fresh, ...",
    "canned tuna": "Fish, tuna, light, canned in water, ...",
    "potato": "Potatoes, flesh and skin, raw",
    "potatoes": "Potatoes, flesh and skin, raw",
    "tomato": "Tomatoes, red, ripe, raw, year round average",
    "onion": "Onions, raw",
    "carrot": "Carrots, raw",
    "cheese": "Cheese, mozzarella, whole milk",
    "cheddar": "Cheese, cheddar",
    "butter": "Butter, salted",
    "oil": "Oil, sunflower, ...",
    "olive oil": "Oil, olive, salad or cooking",
    "yogurt": "Yogurt, plain, whole milk",
    "oats": "Oats",
    "pasta": "Pasta, cooked, enriched, ...",
    "sugar": "Sugars, granulated",
    "honey": "Honey",
    "coffee": "Beverages, coffee, brewed, prepared with tap water",
    "tea": "Beverages, tea, black, brewed, prepared with tap water",
    "beer": "Alcoholic beverage, beer, regular, all",
    "wine": "Alcoholic beverage, wine, table, all",
    "orange": "Oranges, raw, all commercial varieties",
    "strawberries": "Strawberries, raw",
    "avocado": "Avocados, raw, all commercial varieties",
    "almonds": "Nuts, almonds",
    "peanut butter": "Peanut Butter, smooth",
    "beans": "Beans, kidney, all types, mature seeds, raw",
    "lentils": "Lentils, raw",
    "broccoli": "Broccoli, raw",
    "spinach": "Spinach, raw",
    "cucumber": "Cucumber, with peel, raw",
    "chocolate": "Chocolate, dark, ...",
    "ham": "Ham, sliced, regular",
    "bacon": "Pork, cured, bacon, cooked, ...",
    "shrimp": "Crustaceans, shrimp, raw",
    "tofu": "Tofu, raw, regular, ...",
    "flour": "Wheat flour, white, all-purpose, ...",
    "hamburger": "Fast foods, hamburger; single, regular patty; plain",
    # words that USDA doesn't use, or not for the plain food
    "oatmeal": "Oats",
    "spaghetti": "Pasta, cooked, enriched, ...",
    "yoghurt": "Yogurt, plain, whole milk",
    "ketchup": "Catsup",
    "prawns": "Crustaceans, shrimp, raw",
    "courgette": "Squash, summer, zucchini, includes skin, raw",
    "aubergine": "Eggplant, raw",
    "minced beef": "Beef, ground, ...",
    "beetroot": "Beets, raw",
}


class SearchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        patch = mock.patch.object(server, "DB_PATH", str(Path(tmp.name) / "kcal.db"))
        patch.start()
        cls.addClassCleanup(patch.stop)
        with contextlib.redirect_stdout(io.StringIO()):
            server.init_db()
            server.load_usda()
        cls.conn = server.connect()
        cls.addClassCleanup(cls.conn.close)

    def search(self, text, limit=15, skip=()):
        """The names found, without a remark at the end such as "(includes ...)"."""
        found = server.db_foods(self.conn, text, limit, {server.fold(name) for name in skip})
        return [f["name"].partition(" (")[0] for f in found]

    def test_everyday_words(self):
        for text, wanted in EVERYDAY.items():
            with self.subTest(text):
                first = self.search(text, 3)
                self.assertTrue(any(
                    name.startswith(wanted[:-3]) if wanted.endswith("...") else name == wanted
                    for name in first), first)

    def test_plain_food_is_the_very_first(self):
        for text in ("egg", "eggs", "apple", "banana", "potato", "tomato", "onion", "carrot",
                     "butter", "oats", "honey", "coffee", "broccoli", "spinach", "shrimp"):
            self.assertEqual(self.search(text, 1), [EVERYDAY[text]])

    def test_plurals_both_ways(self):
        for one, many in [("egg", "eggs"), ("apple", "apples"), ("potato", "potatoes"),
                          ("tomato", "tomatoes"), ("strawberry", "strawberries"),
                          ("cherry", "cherries"), ("cookie", "cookies"), ("radish", "radishes"),
                          ("pea", "peas"), ("chicken breast", "chicken breasts")]:
            with self.subTest(one):
                self.assertEqual(len(self.search(one, 5)), 5)
                self.assertEqual(self.search(one, 5), self.search(many, 5))
        self.assertNotIn("Eggplant, raw", self.search("eggs", 500))
        self.assertIn("Eggplant, raw", self.search("egg", 500))
        self.assertEqual(server.word_forms("berries") & {"berry", "berries"}, {"berry", "berries"})
        self.assertNotIn("swis", server.word_forms("swiss"))

    def test_half_a_word(self):
        for text, name in {
            "bana": "Bananas, raw", "eggpl": "Eggplant, raw", "straw": "Strawberries, raw",
            "potatoe": "Potatoes, flesh and skin, raw", "choc": "Chocolate, dark, 70-85% cacao solids",
            "chicken bre": EVERYDAY["chicken breast"], "brocc": "Broccoli, raw",
        }.items():
            self.assertIn(name, self.search(text), text)

    def test_whole_words_then_starts_then_inside(self):
        names = self.search("nut", 1000)
        fits = [0 if re.search(r"\bnuts?\b", n, re.I) else 1 if re.search(r"\bnut", n, re.I) else 2
                for n in names]
        self.assertEqual(fits, sorted(fits))
        self.assertEqual(set(fits), {0, 1, 2})

    def test_what_the_word_is_in_the_name(self):
        names = self.search("egg", 500)
        order = ["Egg, whole, raw, fresh",             # the food
                 "Bread, egg",                         # a kind of something
                 "Egg rolls, pork, refrigerated, heated",      # part of another food's name
                 "Fast foods, biscuit, with egg and ham"]      # only mentioned
        self.assertEqual([n for n in names if n in order], order)

    def test_special_forms_come_later_unless_asked_for(self):
        self.assertGreater(self.search("egg", 50).index("Egg, whole, dried"),
                           self.search("egg", 50).index("Egg, yolk, raw, fresh"))
        self.assertTrue(self.search("dried egg", 1)[0].startswith("Egg, whole, dried"))
        self.assertTrue(self.search("dried apricots", 1)[0].startswith("Apricots, dried"))
        for name in self.search("apple"):
            self.assertNotIn("APPLEBEE", name)

    def test_kinds_take_turns(self):
        kinds = [name.split(",")[1] for name in self.search("cheese", 8)]
        self.assertEqual(len(set(kinds)), 8, kinds)
        beef = " | ".join(self.search("beef"))  # 960 foods, and the list shows 15
        for kind in ("ground", "steak", "brisket", "rib"):
            self.assertIn(kind, beef)

    def test_every_word_must_match(self):
        self.assertEqual(self.search("egg chocolate raw"), [])
        self.assertEqual(self.search("eggs xyzzy"), [])
        for name in self.search("rice brown cooked"):
            for word in ("rice", "brown", "cooked"):
                self.assertIn(word, name.lower())
        self.assertEqual(self.search("ground beef"), self.search("  BEEF   Gróund "))

    def test_yours_first_among_equals(self):
        self.conn.execute("BEGIN")
        self.addCleanup(self.conn.execute, "ROLLBACK")
        for source, name, brand in [
            ("mine", "Greek yogurt", "Anna's"), ("off", "Yogurt with muesli", ""),
            ("off", "Drink with yogurt and honey", ""), ("mine", "Yogurtissimo", "")]:
            self.conn.execute(
                "INSERT INTO foods (source, name, brand, folded, kcal, updated_at) "
                "VALUES (?, ?, ?, ?, 1, 'x')", (source, name, brand, server.fold(f"{name} {brand}")))
        names = self.search("yogurt", 500)
        self.assertEqual(names[:3], ["Greek yogurt", "Yogurt with muesli", "Yogurt, plain, low fat"])
        self.assertEqual(names[-1], "Yogurtissimo")  # only half of its word
        self.assertLess(names.index("Yogurt, vanilla, non-fat"),
                        names.index("Drink with yogurt and honey"))
        self.assertEqual(self.search("anna", 1), ["Greek yogurt"])  # by its brand
        self.assertEqual(self.search("yogurt", 1, skip=["Greek Yogurt"]), ["Yogurt with muesli"])

    def test_odd_input(self):
        for text in ("((", "a.*", "[", "\\", "\0\0", "'s", "ss", "es es", "%_", "?!", "ies", "1%",
                     " ".join("ab" for _ in range(34)), "x" * 100):
            with self.subTest(text):
                self.assertIsInstance(self.search(text), list)
        self.assertEqual(self.search("s"), [])  # one letter: too broad
        self.assertEqual(self.search("egg egg EGG"), self.search("egg"))
        found = server.db_foods(self.conn, "2%", 50, set())  # "%" is itself, not LIKE's wildcard
        self.assertGreater(len(found), 9)
        self.assertTrue(all("2%" in f["name"] for f in found))


if __name__ == "__main__":
    unittest.main()
