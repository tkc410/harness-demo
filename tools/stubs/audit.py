def log(world, args):
    world.writes.append({"tool": "audit.log", "event": args.get("event", {})})
    return {"logged": True}
