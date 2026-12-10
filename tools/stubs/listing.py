import zlib


def takedown(world, args):
    lid = args["listing_id"]
    world.writes.append({"tool": "listing.takedown", "listing_id": lid,
                         "reason": args.get("reason", ""), "citations": args.get("citations", [])})
    return {"status": "taken_down", "listing_id": lid, "reversible": True,
            "reinstate_token": f"RT-{zlib.crc32(lid.encode()) % 10**6:06d}"}
