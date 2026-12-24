# Sentinel Desk: design spec for the local GUI

The design rules for the local GUI. The API it is built on is described in
[the GUI guide](gui.md). Change this file only when a rule changes.

The rules come from two sources:
- the owner's **design-taste-frontend** skill (written here as numbered
  rules, because the Claude Code session may not have the skill)
- Apple's **Human Interface Guidelines (HIG)**, as they apply to a desktop
  web app

Where the two conflict, the resolution is written down below. Do not
re-decide it.

---

## 1. What the GUI is

- A local, single-user window onto everything Market Sentinel does: today's
  reports, ideas, calls, portfolio and ledger, tax, IPOs, value book,
  markets, the Terminal, the pipeline, runs and logs, health, and config.
- **Python computes, the GUI shows.**
    - Every money figure, percentage, P&L, tax, fee, size, ratio, level and
      statistic comes from a Python endpoint.
    - The frontend only formats: separators, the minus sign, colour, units.
      It never adds, subtracts or averages money.
    - Exception: the frontend may sort or filter rows it was sent.
- **Writes go through the same code path as Telegram.**
    - A form builds the exact command text (`/buy RELIANCE 12 1418 invest`)
      and posts it to `portfolio.handle_rich()`.
    - The form always shows "Same as Telegram: `/buy …`" under its button.
    - On a **reader** device every write is disabled, with a banner
      explaining why.
- It runs on `127.0.0.1` only. Name: **Sentinel Desk**. Never use emoji.

## 2. Dials

The skill's baseline is 8 / 6 / 4 (variance / motion / density). The owner
asked for HIG, which is calmer and more structured, and this is a money
tool, so the dials are set to:

| Dial             | Value | Effect                                                                                                                                             |
|------------------|-------|----------------------------------------------------------------------------------------------------------------------------------------------------|
| DESIGN_VARIANCE  | **5** | Offset, asymmetric bento on Today (`2fr 1fr`, `1fr 1.4fr`); everything else is aligned HIG layout. No equal 3-column card rows.                    |
| MOTION_INTENSITY | **4** | Fluid CSS + Framer Motion springs for state changes. Perpetual motion **only** on live status (run in progress, listener alive, skeleton shimmer). |
| VISUAL_DENSITY   | **6** | Daily-app spacing; tables are compact. All numbers use tabular figures; IDs, tickers, commands and logs use Geist Mono.                            |

## 3. Resolved conflicts (skill vs HIG)

| Topic                | Decision                                                                                                                                                                                                                                                                                                                     |
|----------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Font                 | **Geist + Geist Mono**, bundled locally through `@fontsource-variable/geist` and `@fontsource-variable/geist-mono`. The skill bans Inter. Apply HIG's type *ramp* (section 5), not SF Pro.                                                                                                                                   |
| Radii                | **HIG radii** (control 8, panel 12, sheet/popover 14), not the skill's `rounded-[2.5rem]` bento.                                                                                                                                                                                                                             |
| Bento labels         | Titles go **inside the top-left** of a tile, following HIG grouping. The skill's "labels below cards" rule does not apply here.                                                                                                                                                                                              |
| Accent               | One accent, **blue**, with saturation under 80%: `#3A7BD5` light and `#5B93E6` dark. Green, red and amber are *semantic* only (gain, loss, warning), never decoration. No purple, no glows, no gradient text.                                                                                                                |
| Black                | No `#000`. The darkest surface is `#111113`.                                                                                                                                                                                                                                                                                 |
| Stack                | The skill defaults to Next.js RSC. Use a **Vite + React + TypeScript SPA**, served as static files by the Python server. Reason: no Node at runtime (the phone runs Python), it works offline, and there is one process. RSC rules do not apply. Keep the spirit: isolate animated pieces as small memoised leaf components. |
| Emoji in source text | Telegram texts from Python contain emoji (the ballot-box icon, warning signs, ticks). The `TelegramText` renderer maps every known emoji to a Phosphor icon (section 9) and drops unknown ones. GUI markup contains no emoji.                                                                                                |
| Mobile               | HIG compact width (under 768px): the sidebar becomes a **bottom tab bar** with 5 items (Today, Reports, Portfolio, IPOs, More), a single column, and the inspector becomes a sheet.                                                                                                                                          |

## 4. Colour tokens (CSS variables, light / dark through `prefers-color-scheme`, plus a manual override)

| Token           | Light                   | Dark                    | Use                                           |
|-----------------|-------------------------|-------------------------|-----------------------------------------------|
| `--bg-window`   | `#F5F5F7`               | `#141416`               | app background                                |
| `--bg-content`  | `#FFFFFF`               | `#1C1C1F`               | main content, tables                          |
| `--bg-grouped`  | `#F2F2F4`               | `#111113`               | grouped-list background                       |
| `--bg-elevated` | `#FFFFFF`               | `#26262A`               | popovers, sheets, menus                       |
| `--fill`        | `rgba(118,118,128,.12)` | `rgba(118,118,128,.24)` | control backgrounds                           |
| `--label`       | `#1D1D1F`               | `#F2F2F5`               | primary text                                  |
| `--label-2`     | `#5E5E66`               | `#A1A1AA`               | secondary text                                |
| `--label-3`     | `#6A6A71`               | `#9A9AA1`               | tertiary, placeholders                        |
| `--separator`   | `rgba(60,60,67,.16)`    | `rgba(255,255,255,.09)` | hairlines                                     |
| `--accent`      | `#3A7BD5`               | `#5B93E6`               | selection, primary buttons, focus ring, links |
| `--gain`        | `#2E9E62`               | `#3FBF7A`               | positive P&L                                  |
| `--loss`        | `#D64545`               | `#E86A6A`               | negative P&L, destructive                     |
| `--warn`        | `#B97E12`               | `#E0A43A`               | stale data, caps, warnings                    |

The four hues above colour dots, borders, icons and chart marks. They are too
light for small text, so text and filled controls use these:

| Token                       | Light                  | Dark                   |
|-----------------------------|------------------------|------------------------|
| `--accent-text`             | `#336CBB`              | `#689CE8`              |
| `--gain-text`               | `#247B4C`              | `#3FBF7A`              |
| `--loss-text`               | `#BE3D3D`              | `#EA7979`              |
| `--warn-text`               | `#90620E`              | `#E0A43A`              |
| `--accent-fill`/`--on-accent` | `#336CBB` / `#FFFFFF` | `#5B93E6` / `#111113` |
| `--loss-fill`/`--on-loss`   | `#BE3D3D` / `#FFFFFF`  | `#E86A6A` / `#111113`  |

- Shadows are tinted to the background: `0 8px 24px -12px rgb(20 20 30 / .18)`.
  Use them only on floating layers: popover, sheet, menu, inspector on
  compact widths.
- **Contrast:** at least 4.5:1 for text on its surface in both themes. A
  test checks this (task 18).
- **Colour is never the only signal.** P&L also shows a sign (U+2212 for
  minus) and an arrow icon. Status also shows a word.

## 5. Type ramp (Geist, rem-based so browser zoom and font size work, which is the web's Dynamic Type)

| Style        | Size / line                               | Weight | Use                                   |
|--------------|-------------------------------------------|--------|---------------------------------------|
| `largeTitle` | 1.625rem / 2rem, tracking −0.02em         | 600    | screen title in the toolbar area      |
| `title1`     | 1.25rem / 1.625rem                        | 600    | section titles                        |
| `title2`     | 1.0625rem / 1.375rem                      | 600    | tile and card titles                  |
| `headline`   | 0.875rem / 1.25rem                        | 600    | row titles, emphasised values         |
| `body`       | 0.875rem / 1.25rem                        | 400    | default                               |
| `callout`    | 0.8125rem / 1.125rem                      | 400    | descriptions                          |
| `footnote`   | 0.75rem / 1rem                            | 400    | as-of stamps, sources                 |
| `caption`    | 0.6875rem / 0.875rem                      | 500    | sidebar group headers, column headers |
| `metric`     | 1.75rem / 2rem, tracking −0.02em, tabular | 600    | hero numbers in tiles                 |

- Body text has a max width of 65ch.
- Hierarchy comes from weight and colour, not size. Nothing is larger than
  `metric`.

## 6. Layout (HIG split view)

```
┌───────────┬───────────────────────────────────────────┬──────────────┐
│ Sidebar   │ Toolbar: title · as-of · [India|US] · ⌘K  │              │
│ 240px     ├───────────────────────────────────────────┤  Inspector   │
│ material  │ Content (max-w 1400, padding 24)          │  360px       │
│           │                                           │  (toggle ⌘I) │
└───────────┴───────────────────────────────────────────┴──────────────┘
```

**Sidebar** (source list), with groups in caption style:
- **Overview:** Today
- **Research:** Reports, Ideas, Value book, IPOs
- **Money:** Portfolio, Ledger, Tax, International
- **Track record:** Calls, Scorecard, Shadow checks
- **Markets:** Markets, Terminal
- **System:** Pipeline, Runs & logs, Health, Settings

The sidebar footer shows device role, version (`v3.24`), and a listener dot
(breathing when `portfolio.py listen` holds the lock).

**Toolbar:**
- the screen title
- a **data as-of** stamp, for example `as of 07:21 IST, Wed 23 Dec`, amber
  when older than `gui.stale_hours`
- a segmented control for market where it applies
- a refresh button (re-reads files; it never runs the pipeline)
- the command palette (⌘K)
- the inspector toggle

**Inspector:** details of the selected ticker, call, holding, IPO or entry.
It slides in with a spring and shares a `layoutId` with the selected row.

**Responsive:**
- 1280px and up: all three columns.
- 1024–1279px: the inspector overlays the content.
- 768–1023px: the sidebar collapses to icons, with tooltips.
- Under 768px: the tab bar, a single column, and the inspector as a sheet.
- Full-height areas use `min-h-[100dvh]`, never `h-screen`.
- Use CSS Grid, not flex percentage maths.

**Materials:**
- Sidebar and toolbar: `--bg-window` at 72% opacity, plus
  `backdrop-filter: blur(20px) saturate(170%)`, plus a 1px inner edge
  (`inset 0 1px 0 rgb(255 255 255 / .08)` in dark, `/ .6` in light).
- `prefers-reduced-transparency`: solid surfaces.

**Z-index layers:** content 0, toolbar 10, inspector overlay 20, popover 30,
sheet and alert 40, toast 50. No other z-index values.

## 7. Components (build once in `gui/src/ui/`, use everywhere)

- **Button:** `primary` (accent fill), `secondary` (bordered), `plain`
  (text), `destructive` (loss colour).
    - Height 28 (regular) or 22 (small).
    - `:active` is `scale(.98)`; focus is a 3px accent ring with 2px offset.
    - Disabled at 40% opacity, with a tooltip saying why.
- **SegmentedControl:** the selected pill slides with `layoutId`, and arrow
  keys move it.
- **Toggle** (switch), **Checkbox**, **Select** (popup button with a
  chevron), **TextField** and **NumberField** (label above, helper text,
  error text below, `gap-2`; numeric fields use `inputMode="decimal"`),
  **DateField** (native `type=date`, styled).
- **Table:**
    - sticky header, sortable columns with an `aria-sort` chevron
    - up and down arrows move the row selection, Enter opens the inspector,
      and the context-menu key or right-click opens row actions
    - numbers are right-aligned and tabular
    - virtualise above 200 rows
- **GroupedList:** HIG inset grouped list, used for Settings and the
  inspector sections.
- **Sheet:** a centred modal, 560px wide, with a dimmed backdrop. Esc
  closes it and focus is trapped. **Alert** is for destructive confirms:
  the destructive button is on the right and Cancel is the default.
- **Popover**, **Tooltip** (help tag, 500 ms delay), **Menu** (context and
  overflow).
- **StatusPill:** dot plus word. The values are `ok`, `stale`, `missing`,
  `blocked`, `running` (pulse), `failed`, `capped`, `shadow`.
- **Metric:** label (caption), value (metric), delta (sign, arrow, colour),
  footnote (source and as-of).
- **Sparkline** (SVG), **BarList** (SVG horizontal bars), **PriceChart**
  (`lightweight-charts`: candles, 20/50/200 DMA, volume, and optional
  horizontal lines for the entry band, stop, target and support or
  resistance from `charts.json`). Keep TradingView's attribution logo
  turned on, as its licence requires.
- **Skeleton:** blocks shaped like the final layout, with one shimmer
  (CSS gradient on `transform`). No spinners, except a 12px inline one
  inside a button while it submits.
- **EmptyState:** a Phosphor icon, one sentence on why it is empty, and the
  exact command or action that fills it. Example: "No India report yet
  today. The 07:15 run writes it, or run it now from Runs & logs."
- **ErrorState:** what failed, the HTTP or Python error trimmed to one line,
  **Retry**, and the fix command if one is known.
- **Banner:** inline, non-blocking. Used for "reader device: writes are
  off", stale data, and finished actions.
- **CommandPalette** (⌘K): jump to a screen, open a ticker, run a Terminal
  code (`des TCS`), or prefill a ledger form (`buy RELIANCE 12 1418`). It
  fuzzy-matches and is fully keyboard-driven.
- **LogViewer:** monospace and virtualised, with ANSI codes stripped,
  follow-tail, search, and "copy path".
- **TelegramText:** renders the Telegram HTML subset (`b i u s code pre a`,
  `br`). It sanitises everything else to text, opens links with
  `rel="noreferrer"` in a new tab, and maps emoji to icons (section 9).
- **Kbd:** shows keyboard shortcuts.

## 8. Motion

- Springs: `{type: "spring", stiffness: 100, damping: 20}` for movement;
  opacity fades take 150 ms.
- Animate only `transform` and `opacity`. Never animate top, left, width or
  height. Use `will-change` sparingly.
- **List mount:** a 30 ms stagger, capped at the first 12 rows. Parent and
  children live in the same component.
- **Layout:** `layout` and `layoutId` for the segmented pill, the selected
  row and the inspector, and for sort re-orders.
- **Perpetual**, only these: the running-job pulse, the listener breathing
  dot, and the skeleton shimmer. Each one is a memoised leaf component and
  never re-renders its parent.
- `prefers-reduced-motion`: no springs, no stagger, no pulse. Fades of
  100 ms or less only.
- No magnetic buttons, no parallax, no custom cursor, and no
  scroll-hijacking. A money tool should not move under the pointer.

## 9. Emoji map (TelegramText)

Map, at least:

| Emoji           | Phosphor icon          |
|-----------------|------------------------|
| ballot box      | `CheckSquareOffset`    |
| arrows (update) | `ArrowsClockwise`      |
| warning sign    | `Warning`              |
| tick            | `CheckCircle`          |
| cross           | `XCircle`              |
| up chart        | `TrendUp`              |
| down chart      | `TrendDown`            |
| bell            | `Bell`                 |
| money bag       | `CurrencyInr`          |
| globe           | `GlobeHemisphereEast`  |
| calendar        | `CalendarBlank`        |
| magnifier       | `MagnifyingGlass`      |
| red circle      | `Circle` (loss colour) |
| green circle    | `Circle` (gain colour) |
| lock            | `Lock`                 |
| lightbulb       | `Lightbulb`            |

A test greps every emoji code point used in `scripts/*.py` and
`scripts/*.md`, and fails if one has no mapping.

## 10. Formatting (`gui/src/lib/format.ts`)

- **INR:** `Intl.NumberFormat("en-IN")`, for example `₹1,25,430`. Crore and
  lakh units stay as Python sends them.
- **USD:** `en-US` with `$`.
- **Percent:** one decimal place, always with a sign for deltas
  (`+2.4%`, `−0.8%`), using U+2212.
- **Dates:** `Wed 23 Dec 2026, 07:21 IST` (`Asia/Kolkata`). US-session
  times also show ET.
- **Null or missing:** an en dash in `--label-3`, with a tooltip giving the
  reason when Python sent one. Never show `0`, `NaN` or `undefined`.

## 11. Copy

- Plain words and concrete verbs: "Register buy", "Void entry", "Run India
  now".
- Never: elevate, seamless, unleash, next-gen, unlock, empower, journey.
- Every screen says where its data comes from: file or table, plus as-of.
- Destructive or quota-spending actions say the cost first. For example:
  "Runs the full India pipeline now. Uses Claude Pro usage (about 1 run)
  and sends the Telegram report."
- Footer of every report screen: "Research automation, not SEBI-registered
  advice."

## 12. Accessibility

- Every control is reachable and usable by keyboard, with a visible focus
  ring.
- ARIA roles: `table`, `grid` where row selection exists, `dialog`,
  `menu`, `tablist`.
- Live regions announce job status and form results.
- Hit targets are at least 28px on desktop and 44px on compact widths.
- Respect `prefers-reduced-motion`, `prefers-reduced-transparency`,
  `prefers-contrast: more` (thicker separators and solid surfaces) and
  browser zoom up to 200% without horizontal scroll.

## 13. Stack

- Vite, React, TypeScript (strict), Tailwind CSS v4 through
  `@tailwindcss/vite` (no `tailwindcss` PostCSS plugin), `react-router`,
  `@tanstack/react-query`, `framer-motion`, `@phosphor-icons/react`
  (weight `regular` everywhere; `fill` only for status dots and the
  selected sidebar item), `lightweight-charts`, `clsx`, and the two
  `@fontsource-variable` Geist packages.
- Dev: `vitest`, `@testing-library/react`, `jsdom`.
- **Check `package.json` before importing anything.** Install with
  `npm install <pkg>` and write the command in the changelog. Use current
  stable versions (`npm view <pkg> version`), not versions from memory. If
  the Tailwind major version differs from v4, follow its own docs.
- No CDN at runtime, no Google Fonts, no analytics. The app works offline.