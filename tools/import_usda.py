#!/usr/bin/env python3
"""Make app/usda_foods.json.gz, the generic foods that come with kcal, from USDA FoodData Central's
"SR Legacy" data. Only needed to change what the file holds; kcal loads it by itself on start.

  python3 tools/import_usda.py FoodData_Central_sr_legacy_food_csv_2018-04.zip [output file]

The zip (public domain, about 6 MB) is the CSV download of SR Legacy, USDA's final 2018 release:
  https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip

Keeps kcal, protein, fat and carbs per 100 g, and the portion weights kcal can use: 1 cup,
tbsp, tsp, slice and serving, and one piece (from "1 medium", "1 large", "1 piece", "1 fruit"
and the like, preferring medium). Baby foods are left out. The same zip gives the same file,
byte for byte, so anyone can check it. Look inside with: zcat app/usda_foods.json.gz | less
"""
import csv
import gzip
import io
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import server  # noqa: E402  (limits, name clean-up)

NUTRIENT_IDS = {"1008": "kcal", "1003": "protein", "1004": "fat", "1005": "carbs"}
SIMPLE_UNITS = {
    "cup": "cup", "cups": "cup", "tbsp": "tbsp", "tablespoon": "tbsp", "tablespoons": "tbsp",
    "tsp": "tsp", "teaspoon": "tsp", "teaspoons": "tsp", "serving": "serving",
    "slice": "slice", "slices": "slice",
}
# Words that mean "one of it" as a piece, best first: a medium one is the typical piece.
PIECE_WORDS = [
    "medium", "piece", "item", "fruit", "each", "whole", "unit", "egg", "bar", "cookie",
    "cracker", "muffin", "bagel", "roll", "bun", "biscuit", "tortilla", "pancake", "waffle",
    "patty", "link", "sausage", "fillet", "breast", "thigh", "drumstick", "wing", "leg",
    "large", "small", "extra",
]
PIECE_RANK = {w: i for i, w in enumerate(PIECE_WORDS)}


def portion_unit(text):
    """(kcal unit, rank) for a USDA portion like "cup, chopped" or "medium (7" long)", or None.
    Lower rank wins when a food has several portions for the same unit."""
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        return None
    if words[0] in SIMPLE_UNITS:
        return SIMPLE_UNITS[words[0]], 0
    if "slice" in words or "slices" in words:  # "medium slice", "thin slice"
        return "slice", 1
    if words[0] in PIECE_RANK:
        return "pc", PIECE_RANK[words[0]]
    return None


def read(z, members, name):
    return csv.DictReader(io.TextIOWrapper(z.open(members[name]), encoding="utf-8", newline=""))


def load(zip_path):
    """[fdc_id, name, kcal, protein, fat, carbs, {unit: g in one}] of each food in the zip."""
    with zipfile.ZipFile(zip_path) as z:
        members = {Path(n).name: n for n in z.namelist() if n.endswith(".csv")}
        missing = {"food.csv", "food_nutrient.csv", "food_portion.csv", "food_category.csv"}
        missing -= members.keys()
        if missing:
            sys.exit(f"{zip_path}: not an SR Legacy CSV zip (no {', '.join(sorted(missing))})")
        baby = {r["id"] for r in read(z, members, "food_category.csv")
                if r["description"].strip().lower() == "baby foods"}
        names = {r["fdc_id"]: r["description"] for r in read(z, members, "food.csv")
                 if r["food_category_id"] not in baby}
        values = {}
        for r in read(z, members, "food_nutrient.csv"):
            key = NUTRIENT_IDS.get(r["nutrient_id"])
            if key and r["fdc_id"] in names and r["amount"]:
                values.setdefault(r["fdc_id"], {})[key] = float(r["amount"])
        portions = {}  # fdc_id -> unit -> (rank, seq, grams in one)
        for r in read(z, members, "food_portion.csv"):
            unit = portion_unit(r["modifier"] or r["portion_description"] or "")
            try:
                amount, grams = float(r["amount"] or 0), float(r["gram_weight"] or 0)
                seq = int(r["seq_num"] or 0)
            except ValueError:
                continue
            if not unit or r["fdc_id"] not in names or amount <= 0 or grams <= 0:
                continue
            one = grams / amount
            if not 0 < one <= server.PORTION_LIMIT:
                continue
            best = portions.setdefault(r["fdc_id"], {})
            pick = (unit[1], seq, round(one, 1))
            if unit[0] not in best or pick < best[unit[0]]:
                best[unit[0]] = pick

    foods = []
    for fdc_id, name in names.items():
        v = values.get(fdc_id, {})
        if "kcal" not in v:
            continue
        per = [round(v.get(k, 0), 1) for k in server.NUTRIENTS]
        if any(not 0 <= n <= server.PER100_LIMITS[k] for n, k in zip(per, server.NUTRIENTS)):
            continue
        weights = {u: short(p[2]) for u, p in sorted(portions.get(fdc_id, {}).items())}
        foods.append([int(fdc_id), server.parse_name(name), *map(short, per), weights])
    return sorted(foods, key=lambda f: (f[1], f[0]))  # alike names together: compresses best


def short(n):
    return int(n) if n == int(n) else n  # 89, not 89.0


def pack(foods):
    """The bundled file's bytes: JSON, one food per line, gzipped without a date or file name."""
    about = {
        "source": "USDA FoodData Central, SR Legacy (April 2018), public domain",
        "url": "https://fdc.nal.usda.gov/download-datasets",
        "fields": ["fdc_id", "name", *(f"{k} per 100 g" for k in server.NUTRIENTS),
                   "g in one of a unit"],
    }
    lines = ",\n".join(json.dumps(f, ensure_ascii=False, separators=(",", ":")) for f in foods)
    text = f'{{"about":{json.dumps(about)},\n"foods":[\n{lines}\n]}}\n'
    out = io.BytesIO()
    # Not gzip.compress(): its header differs between Python versions.
    with gzip.GzipFile("", "wb", 9, out, mtime=0) as z:
        z.write(text.encode())
    return out.getvalue()


def main(zip_path, out_path):
    foods = load(zip_path)
    data = pack(foods)
    Path(out_path).write_bytes(data)
    print(f"{out_path}: {len(foods)} foods ({sum(1 for f in foods if f[-1])} with portion weights), "
          f"{len(data) / 1000:.0f} kB")
    return len(foods)


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else server.USDA_FILE)
