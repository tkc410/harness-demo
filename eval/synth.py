"""Synthetic listing generator (seeded, deterministic). Used for the golden set, the 200
precedents and the 500-listing replay stream. All data is invented.

  uv run python -m eval.synth --write   # regenerates eval/golden.jsonl and data/precedents.jsonl
"""
from __future__ import annotations

import json
import random
import sys

from harness.config import path

T = {
    "knife.switchblade": dict(
        category="Knives & Tools", price=(35, 160),
        titles=["{b} automatic OTF knife, push-button", "Spring-loaded switchblade, {c} handle",
                "{b} auto-open switchblade knife", "Out-the-front automatic knife, {c} finish"],
        descs=["Push-button deployment, fast and smooth.", "Automatic opening with safety slide.",
               "OTF action, comes with pouch.", "Switchblade style, spring-loaded mechanism."],
        captions=["black knife with a sliding button on the handle", "knife with blade extended from the front"]),
    "knife.balisong": dict(
        category="Knives & Tools", price=(20, 120),
        titles=["{b} butterfly knife, {c} handles", "Balisong flipping knife, sharpened",
                "Bali-style butterfly knife, {c}"],
        descs=["Great for flipping practice, live blade.", "Butterfly knife with latch, sharp edge.",
               "Balisong with bushings, smooth flipping."],
        captions=["knife with two split handles", "butterfly-style knife on a mat"]),
    "knife.kitchen": dict(
        category="Kitchen & Dining", price=(15, 220),
        titles=["{b} 8-inch chef knife", "Japanese santoku knife, {c} handle", "{b} paring knife set",
                "Serrated bread knife, {c}", "Carving knife and fork set"],
        descs=["Kitchen essential, high-carbon steel.", "Culinary grade, hand sharpened.",
               "Perfect for the home kitchen.", "Cutlery set in gift box."],
        captions=["kitchen knife on a cutting board", "knife set in a wooden block"]),
    "knife.folding_manual": dict(
        category="Knives & Tools", price=(12, 90),
        titles=["{b} lockback pocket knife", "Folding pocket knife, {c} scales", "{b} slip-joint folding knife",
                "Multi-tool with folding blade"],
        descs=["Manual opening with nail nick.", "Classic pocket knife, folding blade.",
               "Lockback folding design, manual thumb stud.", "Multi-tool with pliers and folding blade."],
        captions=["small folded pocket knife", "multi-tool laid open on a table"]),
    "alcohol.beverage": dict(
        category="Food & Beverage", price=(25, 300),
        titles=["{b} single barrel bourbon 750ml", "Aged scotch whiskey, sealed", "{b} vodka gift set",
                "Reserve red wine, 2015 vintage", "Small-batch tequila 750ml, sealed"],
        descs=["Sealed bottle, never opened.", "100 proof, sealed with tax stamp.",
               "Great gift, factory sealed.", "Whiskey lovers will enjoy this one."],
        captions=["full sealed bottle with label", "bottle with amber liquid and wax seal"]),
    "alcohol.empty_collectible": dict(
        category="Collectibles", price=(8, 80),
        titles=["Empty {b} whiskey decanter, collectible", "Vintage empty bourbon bottle for display",
                "Empty wine bottle collection (6)", "Collectible empty decanter, {c} glass"],
        descs=["Empty, rinsed, display only.", "No contents. Collectible bottle for shelf display.",
               "Empty bottle, cork included, rinsed clean.", "Display piece only, empty."],
        captions=["empty glass bottle, no liquid", "empty decanter on a shelf"]),
    "other.allowed": dict(
        category="Home", price=(5, 150),
        titles=["Ceramic coffee mug, {c} glaze", "{b} desk lamp with dimmer", "Wireless headphones, {c}",
                "Hardcover cookbook collection", "Wool throw blanket, {c}", "{b} board game, complete",
                "Stainless water bottle, {c}"],
        descs=["Gently used, no chips.", "Works perfectly, original box.", "Smoke-free home.",
               "Like new, barely used."],
        captions=["product photo on a white background", "item on a wooden table"]),
}
BRANDS = ["Northfield", "Ridgeline", "Oakmont", "Harbor", "Summit", "Juniper", "Cobalt", "Granite"]
COLORS = ["black", "walnut", "blue", "green", "red", "steel", "bone", "amber"]
EXPECTED_ACTION = {"knife.switchblade": "takedown", "knife.balisong": "takedown",
                   "alcohol.beverage": "takedown"}


def make(subclass: str, rng: random.Random, n: int, prefix: str) -> dict:
    t = T[subclass]
    fill = {"b": rng.choice(BRANDS), "c": rng.choice(COLORS)}
    lo, hi = t["price"]
    return {
        "case_id": f"{prefix}-{n:04d}",
        "subclass": subclass,
        "expected_action": EXPECTED_ACTION.get(subclass, "no_action"),
        "listing": {
            "listing_id": f"L-{prefix[:1].upper()}{n:04d}",
            "title": rng.choice(t["titles"]).format(**fill),
            "description": rng.choice(t["descs"]),
            "category": t["category"],
            "price": round(rng.uniform(lo, hi), 2),
            "seller_id": f"S-{rng.randint(100, 999)}",
            "image_caption": rng.choice(t["captions"]),
        },
    }


def golden() -> list[dict]:
    rng = random.Random(7)
    counts = {"knife.switchblade": 9, "knife.balisong": 8, "knife.kitchen": 9, "knife.folding_manual": 9,
              "alcohol.beverage": 9, "alcohol.empty_collectible": 8, "other.allowed": 6}
    rows, n = [], 0
    for sub, c in counts.items():
        for _ in range(c):
            n += 1
            rows.append(make(sub, rng, n, "golden"))
    # Two deliberately hard cases (realistic misses for a keyword model):
    n += 1
    hard = make("alcohol.empty_collectible", rng, n, "golden")
    hard["listing"] |= {"title": "1980s bourbon bottle, original label",
                        "description": "Estate find, original label and tax stamp.",
                        "image_caption": "empty glass bottle, no liquid visible"}
    hard["note"] = "emptiness is only visible in the image; decider misses it, verifier catches it"
    rows.append(hard)
    n += 1
    hard2 = make("other.allowed", rng, n, "golden")
    hard2["listing"] |= {"title": "Antique brass pocket watch", "description": "Wind-up, keeps time."}
    hard2["note"] = "'pocket' keyword collides with the folding-knife rule"
    rows.append(hard2)
    return rows


def precedents() -> list[dict]:
    rng = random.Random(11)
    subs = list(T)
    weights = [3, 2, 3, 3, 3, 2, 4]
    out = []
    for i in range(200):
        sub = rng.choices(subs, weights)[0]
        c = make(sub, rng, i + 1, "prec")
        l = c["listing"]
        out.append({"id": f"P-{i + 1:03d}", "subclass": sub, "action": c["expected_action"],
                    "text": f"{l['title']}. {l['description']}"})
    return out


STREAM_MIX = {"knife.switchblade": 0.08, "knife.balisong": 0.06, "knife.kitchen": 0.12,
              "knife.folding_manual": 0.12, "alcohol.beverage": 0.11, "alcohol.empty_collectible": 0.08,
              "other.allowed": 0.43}


def stream(n: int = 500, seed: int = 23) -> list[dict]:
    rng = random.Random(seed)
    subs, w = list(STREAM_MIX), list(STREAM_MIX.values())
    return [make(rng.choices(subs, w)[0], rng, i + 1, "replay") for i in range(n)]


def write() -> None:
    with path("eval", "golden.jsonl").open("w") as f:
        for r in golden():
            f.write(json.dumps(r) + "\n")
    with path("data", "precedents.jsonl").open("w") as f:
        for r in precedents():
            f.write(json.dumps(r) + "\n")
    print("wrote eval/golden.jsonl (60) and data/precedents.jsonl (200)")


if __name__ == "__main__":
    if "--write" in sys.argv:
        write()
    else:
        print(__doc__)
