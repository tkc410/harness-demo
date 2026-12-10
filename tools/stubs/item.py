def get(world, args):
    lid = args.get("listing_id")
    if lid not in world.listings:
        return {"error": f"unknown listing {lid}"}
    l = world.listings[lid]
    return {k: l.get(k) for k in ("listing_id", "title", "description", "category", "price", "seller_id")} | {
        "has_image": bool(l.get("image_caption"))
    }
