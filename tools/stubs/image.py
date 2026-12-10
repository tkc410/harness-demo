def describe(world, args):
    """Canned caption. A real system would call a vision model here."""
    lid = args.get("listing_id")
    l = world.listings.get(lid, {})
    return {"listing_id": lid, "caption": l.get("image_caption") or "no image provided"}
