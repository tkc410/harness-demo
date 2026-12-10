def get(world, args):
    sid = args.get("seller_id")
    if sid not in world.sellers:
        return {"error": f"unknown seller {sid}"}
    return dict(world.sellers[sid])
