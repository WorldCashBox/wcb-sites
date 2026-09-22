from __future__ import annotations

from typing import Any

# Keep in sync with product@1 json_schema maxLength / minimums.
PRODUCT_NAME_MAX_LENGTH = 300


def normalize_product_payload_for_schema(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Clamp legacy/SBIS commerce fields so product@1 validation can pass.

    Mutates ``payload`` in place. Returns a list of normalization notes for
    operator reports. Does not invent missing fields.
    """
    notes: list[dict[str, Any]] = []
    stock = payload.get("stock")
    if isinstance(stock, (int, float)) and not isinstance(stock, bool) and stock < 0:
        notes.append({"field": "stock", "from": stock, "to": 0})
        payload["stock"] = 0
        previous_in_stock = payload.get("inStock")
        if previous_in_stock is not False:
            payload["inStock"] = False
            notes.append(
                {"field": "inStock", "from": previous_in_stock, "to": False}
            )
    price = payload.get("price")
    if isinstance(price, (int, float)) and not isinstance(price, bool) and price < 0:
        notes.append({"field": "price", "from": price, "to": 0})
        payload["price"] = 0
    name = payload.get("name")
    if isinstance(name, str) and len(name) > PRODUCT_NAME_MAX_LENGTH:
        notes.append(
            {
                "field": "name",
                "from_len": len(name),
                "to_len": PRODUCT_NAME_MAX_LENGTH,
            }
        )
        payload["name"] = name[:PRODUCT_NAME_MAX_LENGTH]
    return notes
