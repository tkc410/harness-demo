import zlib


def open(world, args):  # noqa: A001 - tool name
    lid = args["listing_id"]
    cid = f"C-{zlib.crc32((lid + args.get('summary', '')).encode()) % 10**6:06d}"
    world.writes.append({"tool": "case.open", "listing_id": lid, "case_id": cid,
                         "summary": args.get("summary", "")})
    return {"status": "opened", "case_id": cid, "listing_id": lid}
