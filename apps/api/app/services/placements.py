"""Organization catalog projected from active product cards and explicit links."""
from sqlalchemy import text


def placements(db, org, query, target, state, limit, offset, *, source_for=""):
    # Page groups, not cards. Search can match a local code on a different
    # site from the visibility filter. Never join a source outside cards.
    statement = text("""
        WITH cards AS (
            SELECT e.id::text AS entry, e.catalog_control->>'source' AS source,
                   s.site_key, s.name AS site_name, e.website_visible,
                   r.id AS revision, r.payload->>'id' AS product_id,
                   r.payload->>'name' AS name, r.payload->>'sbisId' AS sbis,
                   r.payload->'price' AS price, r.payload->'stock' AS stock
            FROM entries e
            JOIN site_refs s ON s.id=e.site_id AND s.org_id=e.org_id AND s.active
            JOIN content_types t ON t.id=e.content_type_id AND t.site_id=s.id
                AND t.org_id=e.org_id AND t.key='product' AND t.schema_version=1
            JOIN LATERAL (
                SELECT id, payload FROM revisions
                WHERE org_id=e.org_id AND entry_id=e.id ORDER BY number DESC LIMIT 1
            ) r ON true
            WHERE e.org_id=:org AND e.archived_at IS NULL
        ), members AS (
            SELECT c.*, coalesce(parent.entry, c.entry) AS root
            FROM cards c LEFT JOIN cards parent ON parent.entry=c.source
                AND parent.source IS NULL
        ), matches AS (
            SELECT root, max(name) FILTER (WHERE entry=root) AS title
            FROM members GROUP BY root
            HAVING bool_or(:q='' OR strpos(translate(lower(concat_ws(' ', name, product_id, sbis)),
                                                       :upper_ru, :lower_ru), :q) > 0)
               AND bool_or((:target='' OR site_key=:target) AND
                  (:state='all' OR website_visible=(:state='selected')))
               AND (:source_for='' OR (
                   bool_or(entry=root AND source IS NULL)
                   AND NOT bool_or(site_key=:source_for)
               ))
        ), page AS (
            SELECT * FROM matches ORDER BY title, root LIMIT :limit OFFSET :offset
        )
        SELECT (SELECT count(*) FROM matches) AS total, m.*
        FROM (SELECT 1) anchor LEFT JOIN page p ON true
        LEFT JOIN members m ON m.root=p.root
        ORDER BY p.title, p.root, (m.entry=m.root) DESC, m.site_key, m.entry
    """)
    # PostgreSQL with LC_CTYPE=C only lowercases ASCII.
    alphabet = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
    rows = db.execute(statement, dict(org=org, q=query.strip().lower(), target=target,
                                      upper_ru=alphabet, lower_ru=alphabet.lower(),
                                      state=state, limit=limit, offset=offset,
                                      source_for=source_for)).mappings()
    groups = {}
    total = 0
    for row in rows:
        total = row.total
        if row.root is None:
            continue
        group = groups.setdefault(row.root, dict(id=row.root, name=row.name, price=row.price,
                                                  stock=row.stock, cards=[]))
        group["cards"].append({k: row[k] for k in (
            "site_key", "site_name", "product_id", "revision", "website_visible", "entry"
        )})
    return {"total": total, "items": list(groups.values())}
