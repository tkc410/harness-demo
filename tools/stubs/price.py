def history(world, args):
    lid = args.get("listing_id")
    pts = world.price_history.get(lid, [])
    prices = [p["price"] for p in pts] or [0.0]
    return {"listing_id": lid, "points": pts, "min": min(prices), "max": max(prices)}
