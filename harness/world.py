"""The synthetic 'marketplace' a job runs against. Tool stubs read and write only this."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


def _default_history(listing: dict) -> list[dict]:
    seed = int(hashlib.sha256(listing["listing_id"].encode()).hexdigest()[:6], 16)
    base = float(listing.get("price", 20.0))
    out = []
    for i in range(4):
        wiggle = ((seed >> (i * 3)) % 7 - 3) / 100.0
        out.append({"days_ago": 90 - i * 30, "price": round(base * (1 + wiggle), 2)})
    return out


def _default_seller(seller_id: str) -> dict:
    n = int(hashlib.sha256(seller_id.encode()).hexdigest()[:4], 16)
    return {
        "seller_id": seller_id,
        "legal_name": f"Synthetic Seller {n % 1000:03d}",
        "email": f"{seller_id.lower()}@example.test",
        "phone": f"555-01{n % 100:02d}",
        "account_age_days": 60 + n % 2000,
        "prior_violations": n % 3 if n % 5 == 0 else 0,
        "region": ["US-West", "US-East", "US-Central", "US-South"][n % 4],
    }


@dataclass
class World:
    listings: dict[str, dict] = field(default_factory=dict)
    sellers: dict[str, dict] = field(default_factory=dict)
    price_history: dict[str, list[dict]] = field(default_factory=dict)
    writes: list[dict] = field(default_factory=list)

    @classmethod
    def from_case(cls, case: dict) -> "World":
        listing = dict(case["listing"])
        w = cls()
        w.listings[listing["listing_id"]] = listing
        seller = case.get("seller") or _default_seller(listing["seller_id"])
        w.sellers[seller["seller_id"]] = seller
        w.price_history[listing["listing_id"]] = case.get("price_history") or _default_history(listing)
        return w

    @classmethod
    def minimal(cls, listing_id: str) -> "World":
        w = cls()
        w.listings[listing_id] = {"listing_id": listing_id}
        return w
