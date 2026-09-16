# worldcashbox homepage hero baseline — 2026-09-16

Before the first production registration of `page.home@1`, the public
`https://worldcashbox.ru/` HTML was checked against
`PAGE_HOME_DEFAULT_PAYLOAD` in `apps/api/app/seed.py`.

All ten editorial text fields in the Slice 03 field map match the public hero:
eyebrow; both H1 lines; lead and supporting line; both CTA labels; and the
three benefit labels in their current order. The production Sites database
contains `site_settings@1` only, so no `page.home@1` schema or entry is being
overwritten by the first seed.

This is a **text baseline only**. Media, rendered desktop/mobile parity, SEO
metadata and public-site behaviour must be captured and checked before the
separate preview renderer integration. This check does not make CMS a public
write owner or authorize publication.
