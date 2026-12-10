"""Local tool stubs (MCP-style names). Read tools return canned / synthetic data;
write tools record into World.writes and return a receipt-friendly result."""
from tools.stubs import audit, case, image, item, listing, policy, precedent, price, seller

# name -> (kind, fn, description)
TOOLS = {
    "item.get": ("read", item.get, "Listing facts: title, description, category, price, seller."),
    "seller.get": ("read", seller.get, "Seller record (contains PII; masked by context assembly)."),
    "price.history": ("read", price.history, "Recent price points for a listing."),
    "image.describe": ("read", image.describe, "Canned caption for the listing's main image."),
    "policy.search": ("read", policy.search, "Keyword search over synthetic policy rules."),
    "precedent.search": ("read", precedent.search, "kNN over 200 synthetic past actions."),
    "listing.takedown": ("write", listing.takedown, "Take a listing down (reversible)."),
    "case.open": ("write", case.open, "Open a manual-review case for a listing."),
    "audit.log": ("write", audit.log, "Append an audit event."),
}

TOOL_KINDS = {name: spec[0] for name, spec in TOOLS.items()}
