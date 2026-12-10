# Chimera Command Center: design system

The dashboard is where one person approves messages that get sent, legal filings and money
movement. Every rule below serves that: the look may be striking, but a decision must always
read cleanly and a click must always say what it does.

Tokens live in `src/styles/tokens.css`. Components never use raw colours, sizes or shadows.

## Direction: "instrument glass"

Layered panes of tinted glass over a slow, quiet light field, like the panels of an
instrument cluster. Glass is for **chrome**: the side rail, the phone top bar, toolbars,
dialogs, popovers and queue cards. **Dense content** (drafts, tables, filing packets, the
checklist, forms) sits on an almost opaque *sheet* so text never competes with the backdrop.

Original by construction: our own type pairing (Instrument Sans + JetBrains Mono, both
self-hosted from npm), our own 24px stroke icon set and a three-lens logo mark. No platform
fonts, icons or assets.

What we refuse (anti-slop): rainbow or multi-hue buttons, gradient text, glow stacks,
decorative pills around static metadata, cartoon empty states, icons inside inputs.

## Colour roles

One accent hue (cobalt) carries every action, link, the active nav item and focus.
Neutrals are tinted cool. Status colours are fixed and never re-used decoratively.

| Role | Light | Dark | Use |
|---|---|---|---|
| `--canvas` | `#eef1f7` | `#0a0e18` | Page background under the ambient field |
| `--text` | `#121829` | `#e8ebf4` | Body and titles |
| `--text-secondary` | `#454f68` | `#b3bbcf` | Supporting copy, labels |
| `--text-muted` | `#566079` | `#99a3ba` | Meta (timestamps, ids); still AA |
| `--accent` | `#2840c4` | `#9db0ff` | Primary buttons, links, focus ring, active nav |
| `--on-accent` | `#ffffff` | `#0a1030` | Text on accent fills |
| `--border-control` | `#737d94` | `#6d7790` | Input and checkbox borders (3:1 or more) |
| `--hairline` | ink 10% | white 10% | Row dividers, panel edges |

Ambient light field: light uses cobalt mist `#c7d2fb`, aqua mist `#c5e9e3` and apricot mist
`#f8dcca` on the canvas; dark uses `#1e2d6e`, `#0f3d40` and `#3b2420`. All stay inside a
narrow lightness band, which is what lets text on glass stay legible everywhere.

### Status colours

Every status pill is **opaque** (glass never mutes a warning) and carries a text label, so
colour is never the only signal. Soft pills for states; solid pills for things that need you.

| Tone | Light text / soft bg | Light solid | Dark text / soft bg | Dark solid | Meaning |
|---|---|---|---|---|---|
| danger | `#ad2318` / `#fde8e6` | white on `#c42b20` | `#ffb1aa` / `#4a171a` | `#1c0405` on `#ff7b72` | Needs you, flagged, overdue, rejected, failed, bank flag, over cap |
| notice | `#9a3c0b` / `#ffe8d8` | white on `#b5420f` | `#ffbd8f` / `#45230f` | `#2a1000` on `#ff9a5a` | Swarm flag (raised by the swarm itself) |
| warning | `#7a4800` / `#fff0d1` | `#2e1d00` on `#f0b43e` | `#ffd48a` / `#3f2b0a` | `#241600` on `#f5b947` | Pending, proposed, waiting, alert |
| success | `#196a33` / `#e1f4e6` | white on `#1d7d40` | `#8fe3a7` / `#143521` | `#05210f` on `#5fcf83` | Approved, active, settled, done |
| info | `#0a5f7a` / `#ddf1f8` | white on `#0b6a87` | `#8fdcf5` / `#0f3240` | `#03202b` on `#5cc6e8` | Question, new, informational |
| accent | `#2a3fb8` / `#e5e9ff` | | `#bcc8ff` / `#232d63` | | In progress (applying, submitted, approved-not-sent) |
| neutral | `#434d66` / `#e7eaf1` | | `#c3cada` / `#262d40` | | Expired, discarded, paused, cancelled |

Urgent states also get a 3px solid bar on the leading edge of their row or notice.

### Contrast (WCAG 2.2 AA, worst case)

Measured by compositing each glass tint over **every** ambient colour and keeping the lowest
ratio (`contrast.cjs` in the review scratchpad). Lowest results: body text 12.8:1, secondary
6.8:1, muted 5.2:1, accent text 6.7:1, status text 5.3:1, every pill 5.2:1 or more, input
borders 3.4:1, focus ring 6.7:1. Panel edges are decorative containment; with
`prefers-contrast: more` they become 3:1 borders.

## Glass surface tiers

| Tier | Where | Blur | Tint (light / dark) | Edge | Shadow |
|---|---|---|---|---|---|
| 0 ambient | page | none | canvas + 3 radial lights | none | none |
| 1 chrome | side rail, phone top bar, dialog, nav drawer | `blur(22px) saturate(170%)` | `#f7f9fd` 62% / `#151b2b` 62% | specular rim (bright top-left fading to clear) + 1px ink hairline | `--elev-2` |
| 2 panel | cards, queue panels, page toolbars | none (the field behind is smooth, so blur adds nothing but cost) | `#fbfcfe` 72% / `#151b2a` 74% | specular rim + hairline | `--elev-1` |
| 3 sheet | drafts, tables, packets, checklist, forms, notices | none | `#ffffff` 96% / `#121726` 95% | hairline only | none |

Rules:
- `backdrop-filter` only on tier 1, and never on an element inside another blurred element.
- No blur on scrolling regions. The page scrolls; blurred chrome is fixed or sticky.
- Inner glow: `inset 0 1px 0` white highlight (light 70%, dark 8%). No outer glows.
- `@supports not (backdrop-filter)`: tier 1 tint rises to 94%.
- `prefers-reduced-transparency: reduce` (or the in-app "Reduce transparency" switch): every
  tier becomes opaque, blur off, ambient field flattened to the canvas.
- `prefers-contrast: more`: opaque tiers, 3:1 borders on every surface, secondary text
  promoted to body colour, thicker focus ring.

## Typography

Instrument Sans Variable for UI; JetBrains Mono Variable for ids, env var names, payload JSON
and code. Tabular numerals on money, counts and times. Weights: 400, 500, 600 only.

| Token | Size / line height | Use |
|---|---|---|
| `--text-xs` | 12 / 1.4 | Meta only: timestamps, ids, hints |
| `--text-sm` | 14 / 1.5 | Table cells, list rows, labels, buttons |
| `--text-md` | 16 / 1.55 | Body, drafts, form values |
| `--text-lg` | 18 / 1.35 | Panel titles |
| `--text-xl` | 20 / 1.3 | Section titles, money figures |
| `--text-2xl` | 24 / 1.2 | Page title on phones |
| `--text-3xl` | 30 / 1.15 | Page title, letter-spacing -0.015em |

Prose (drafts, explanations) is capped at 72ch.

## Spacing, radius, elevation, motion

- Spacing (4pt micro, 8pt major): `--space-1` 4, `-2` 8, `-3` 12, `-4` 16, `-5` 20, `-6` 24,
  `-8` 32, `-10` 40, `-12` 48, `-16` 64.
- Radius: `--radius-xs` 6 (pills inside rows), `--radius-sm` 10 (inputs, buttons),
  `--radius-md` 14 (sheets, list items), `--radius-lg` 20 (panels), `--radius-xl` 26 (chrome,
  dialogs), `--radius-full` 999.
- Elevation: `--elev-1` `0 1px 2px` + `0 12px 32px -16px` at ink 6–7% (light) / black 45%
  (dark); `--elev-2` adds a `0 24px 60px -24px` layer; `--elev-3` for dialogs.
- Motion: four durations only: `--dur-1` 100ms (press), `--dur-2` 150ms (hover, exits),
  `--dur-3` 200ms (state change, dialog and drawer enter), `--dur-4` 300ms (largest moves).
  Enter uses `--ease-out` `cubic-bezier(.2,.8,.2,1)`, exit `--ease-in`. Movement is
  `transform` and `opacity`; hover may also change colour. The ambient field drifts on a
  120s loop by transform alone, in coarse steps so the glass above it re-samples rarely.
  `prefers-reduced-motion`: no drift, no parallax, transitions cut to 1ms.

## Components

- **Button**: 40px tall (32px `sm`, both above the 24px target minimum). Variants: `primary`
  (accent fill), `secondary` (sheet fill, control border), `quiet` (text only), `danger`
  (solid red, only inside a confirmation), `danger-quiet` (red text and border, opens a
  confirmation). Labels are verb + object ("Approve transfer", "Record my submission").
  Busy shows a spinner and keeps the label. Disabled is 50% and `cursor: not-allowed`.
- **Icon button**: 44px square (32px in dense toolbars), always with `aria-label`; the
  same text shows as a tooltip on hover and on keyboard focus (never `title`). The tooltip
  exists only while shown, so it never widens the page.
- **Field**: label above, 40px input on a sheet fill with a 3:1 border, hint below in
  `--text-xs`, error in danger text with `aria-invalid`. Required fields marked with "*".
- **Pill**: status only, opaque, `--radius-full`, 12–13px medium. Never around static metadata.
- **Notice**: one component, `UiNotice`: sheet fill, 3px tone bar, tone icon (set by the
  tone, so a warning never appears without one), title + body, optional action and dismiss.
  `role="alert"` for errors, `role="status"` for results.
- **Data states**: `StateBlock` takes a `useAsync` source and renders skeleton, error with
  Try again, or empty state inside the same frame.
- **Panel**: tier 2, header (title, count, actions) + body. A list or table inside a panel is
  framed by hairlines.
- **Data table**: tier 3 sheet, 14px cells, hairline rows, sticky-free, horizontal scroll on
  narrow screens, numeric columns right-aligned with tabular figures.
- **Queue list**: rows are buttons; the selected row gets an accent bar and sheet fill;
  urgent rows a danger bar.
- **Tabs**: a glass segmented strip; the active tab is a sheet "lens" with accent text.
- **Dialog**: tier 1 glass over a 40% ink scrim, focus trapped, Escape closes, Cancel
  focused first on destructive dialogs, the confirm button names the action.
- **Nav**: side rail at 1024px and up; below, a sticky glass top bar with a menu button that
  opens the nav as a drawer. Counts on Approvals and Money are solid danger pills with
  accessible names ("3 pending").
- **States**: every data region has loading (skeleton rows, `aria-busy`), empty (title,
  one sentence, next action) and error (API `detail` text + Retry).
