# @wcb/ui — product UI contract

Shared tokens and controls for WorldCashBox platform modules (Office, Content Hub, Site Chat; later CRM / site admin). This is **task-focused product UI**, not marketing.

Canon: Office. Modules may keep feature CSS locally. Do not put domain tokens (KB entity hues, board priority, Hub inbox) in this package.

## Register

Quiet internal tools. Lime brand on a warm green-black dark theme. One family (Onest), tonal surfaces, color-shift interactions.

## Type

- **Onest** is the platform override of the anti-slop Google-font reject list. It is already the Office house face; keep it for cohesion across modules.
- Mono only for data: secrets, codes, timestamps, tables.
- Display tracking stays around `-0.03em`. Body leading is `1.5`.
- **Figures default to proportional** (`font-variant-numeric: proportional-nums`). Do **not** use `tabular-nums` for money, KPIs, or count badges — with Onest, equal-width digits make `1` look full-width (e.g. sparse `13` in segment counters). Mild `--tracking-nums` (~`-0.02em`) is enough for density. Use tabular only if a real column of amounts must align by place value, and document why.

## Color

- Palette is lime `--brand-*` plus ink/page surfaces. Dark is green-black (`#0b100c`), not cool blue-charcoal or indigo slate.
- No purple, no candy/pastel page gradients, no blue-to-purple washes.
- Primary button uses `--btn-primary-fg` on `--btn-primary-bg` (must stay readable). Body text must clear its surface.

## Controls

- Buttons: tonal fill or quiet border. No glow, no blurred drop shadow, no hover `translate`/`scale`.
- Do not ship a filled-primary + outlined-secondary pair as the default action row. One clear action, or two actions that are not that couplet.
- Theme toggle is a square icon button (`.theme-toggle`), not a sun-moon pill.
- Status chips only where status is the job. Do not wrap every label in a pill.
- Icons and logos sit as bare marks. No colored tile behind a glyph.

## Surfaces and motion

- Depth from tone and a self-colored border, not an all-around soft bloom or accent-border hover-lift.
- Control motion is color/border transitions only.
- Content is visible by default. Never gate text or controls on an entrance `opacity: 0`.

## Shell

Shared app chrome lives here: `shell.css` + `react/AppShell` (sidebar modes Закреплено / По наведению / По кнопке, topbar, `.main` column, brand lockup, `TopbarAccount`). Optional `pageActions` slot and `mainWide` for list+detail workspaces. Canon is Office. Modules must not fork a second shell — fix here, sync vendor, reuse.

## What stays in the app

Feature screens, domain tokens (KB / board / Hub inbox), notification bell content, brand image assets under `/public`. Logout/session wiring and `/auth/me` fetch stay in the module; pass `displayName` into shared `TopbarAccount`.
