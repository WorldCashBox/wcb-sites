"""Catalog policy is private metadata. Public payloads keep their existing schema."""
from copy import deepcopy

from sqlalchemy import select

from app.models import Entry, Revision

SHARED = ("sales", "name", "price", "stock", "inStock", "priceUpdatedAt", "stockUpdatedAt")
REVIEW = ("name", "price", "stock", "inStock")


def excluded_products(db, org, site_id, type_id):
    latest = (select(Revision.payload["sbisId"].astext)
              .where(Revision.org_id == org, Revision.entry_id == Entry.id)
              .order_by(Revision.number.desc()).limit(1).correlate(Entry).scalar_subquery())
    rows = db.execute(select(Entry.entry_key, Entry.catalog_control["excluded"].astext, latest)
                      .where(Entry.org_id == org, Entry.site_id == site_id,
                             Entry.content_type_id == type_id, Entry.archived_at.is_not(None)))
    keys, identities = set(), set()
    for key, excluded, identity in rows:
        keys.add(key)
        if excluded or identity:
            identities.add(excluded or identity)
    return keys, identities


def merge_import(entry, current, incoming, default_mode):
    control = deepcopy(entry.catalog_control or {})
    mode = control.get("mode", default_mode)
    result = deepcopy(current)
    if not current.get("sbisId") or (incoming.get("sbisId") is not None and
                                    str(incoming["sbisId"]) != str(current["sbisId"])):
        return result
    if mode == "off" or control.get("source"):
        return result
    if mode == "stock":
        for key in ("stock", "inStock", "stockUpdatedAt"):
            if key in incoming:
                result[key] = incoming[key]
        return result

    # Compare against the last reviewed external value. A rejected value
    # should not reappear until the source changes again.
    base = control.setdefault("base", {})
    pending = control.setdefault("pending", {})
    for key in REVIEW:
        if key not in incoming:
            continue
        value = incoming[key]
        if current.get(key) == value:
            base[key] = value
            pending.pop(key, None)
        elif key in base and base[key] == value:
            pending.pop(key, None)
        else:
            pending[key] = value
    entry.catalog_control = control
    return result


def shared_payload(local, source):
    result = deepcopy(local)
    for key in SHARED:
        if key in source:
            result[key] = source[key]
        else:
            result.pop(key, None)
    return result
