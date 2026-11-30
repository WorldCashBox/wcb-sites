# Slice 12 — catalog product selection

## Decision

Catalog managers need to keep the complete SBIS inventory in Sites while
choosing which products appear on the public site. Product selection is
separate from CMS archival:

- `entries.website_visible` controls inclusion in the next public catalog
  release;
- `entries.archived_at` removes a product from the active CMS inventory and
  therefore is not used for temporary exclusion from the website;
- the product revision payload and `worldcashbox-catalog@1` contract stay
  unchanged.

The migration defaults existing entries to visible so the current catalog is
preserved. Newly created products in the CMS and products first created by the
SBIS bulk upsert start hidden. Both SBIS update paths preserve the manager's
selection on existing products.

## Manager workflow

The Products screen filters by category and website selection. Managers can
select all results, choose whether the selected products should appear on the
site, and save that choice as one atomic update. The operation checks both the
current product revision and current visibility before applying changes. The
product list shows the saved selection; it does not claim that a pending change
is already live.

`POST /api/v1/sites/{site_key}/products/visibility` accepts the selected product
IDs, their expected current revision IDs, and expected/current visibility.
Stale selections fail without partially changing the batch.

## Release behavior

Catalog releases include only active products whose `website_visible` value is
true. Hidden products do not contribute media assets or block publication for
taxonomy mismatches. The catalog taxonomy snapshot, product payload schema,
receiver contract, and rollback validation remain unchanged.

SBIS sync and bulk upsert only update CMS revisions. They do not select products
for the website, create releases, or change `CMS_CATALOG_PUBLIC_RELEASE_ID`.
After a manager saves selection and publishes a catalog release, the operator
still has to pin that release before the public site changes.

The scoped SBIS machine integration reads the complete active CMS product list,
including products hidden from the public release. The list endpoint is limited
to the configured organization and site and does not grant publish or rollback
permissions. Price and stock updates match exact SBIS IDs, codes, or articles;
ambiguous matches are skipped and reported. The public catalog snapshot is not
an input to the CMS sync.

## Category editor

The Categories screen shows each category's icon, a preview of its subcategories,
and the number of active products selected for the next catalog release. This
count includes products assigned to the category, regardless of subcategory. It
is a CMS selection, not a count of products confirmed live on the pinned site.

Opening a category displays its editor in a separate panel. Managers can edit the
name, required icon, and subcategory names; identifiers are generated for new
items and preserved for existing items. Valid changes are saved automatically as
a taxonomy draft. A temporary notification confirms a successful save. Ordering
and deletion are available in the editor; deleting a category or subcategory
with products requires choosing how to handle the affected products before the
changes are saved. Errors and incomplete required fields stop autosave.

The publication control refers to the whole catalog stream, including selected
products and taxonomy. Publishing creates a release; delivery and the public
site pin remain separate operator-owned steps.
