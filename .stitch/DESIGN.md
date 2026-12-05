# Design System: FinHub Quant Workbench

## 1. Visual Theme & Atmosphere
An institutional quantitative research workbench tailored for A-share equities, ETFs, and convertible bonds grid trading. The atmosphere is clinical, precision-engineered, and calm — prioritizing effortless legibility over prolonged research sessions. Information density sits at 7 out of 10 (Cockpit-Balanced): dense enough to compare 19 statistical metrics or multi-fold backtest plateaus side by side without visual clutter, yet separated by crisp 1px structural borders and purposeful spatial rhythm. Light mode is the primary default with a warm neutral gray-white canvas, paired with a high-contrast deep charcoal-slate dark mode.

## 2. Color Palette & Roles

### Light Mode (Default)
- **Canvas Off-White** (#F6F7F9) — Primary application background surface
- **Pure Panel** (#FFFFFF) — Elevated cards, tables, drawers, and primary containers
- **Subtle Slate** (#EEF1F5) — Secondary panels, table headers, input wells, and hover fills
- **Whisper Border** (#E2E8F0) — Hairline 1px structural dividers and card outlines
- **Strong Border** (#CBD5E1) — Interactive control borders and active focus dividers
- **Charcoal Ink** (#111827) — Primary headings, numeric KPIs, and body copy
- **Slate Ink** (#475569) — Secondary descriptions, table labels, and form captions
- **Muted Steel** (#64748B) — Metadata, timestamps, axis ticks, and placeholder copy
- **Institutional Cobalt** (#1D4ED8) — Single primary accent for active nav states, primary CTAs, and focus rings (hover `#1E40AF`, soft tint `#EFF6FF`)

### Dark Mode (Deep Charcoal-Slate)
- **Abyssal Slate** (#0D1117) — Primary dark canvas (never pure `#000000`)
- **Carbon Surface** (#151B23) — Card, sidebar, and panel background
- **Elevated Slate** (#1C2430) — Hover fills, secondary wells, and table headers
- **Slate Hairline** (#26303D) — 1px structural borders and dividers
- **Ice Ink** (#E6EDF3) — Primary text and KPI figures
- **Cool Muted** (#8B949E) — Secondary text, descriptions, and axis labels
- **Sky Cobalt** (#60A5FA) — Dark-mode primary accent (soft tint `#172554`)

### A-Share Financial Semantics
- **Bull Crimson** (#C62828, soft `#FEF2F2`; dark `#F87171`) — Positive returns, price gains, net inflows, buy levels
- **Bear Emerald** (#15803D, soft `#F0FDF4`; dark `#4ADE80`) — Negative returns, drawdowns, net outflows, sell levels
- **Amber Caution** (#B45309, soft `#FFFBEB`; dark `#FBBF24`) — Stale data warnings, L2 inference tags, degraded source status

## 3. Typography Rules
- **Display & UI Sans:** `Plus Jakarta Sans`, paired with Chinese system sans fallback (`PingFang SC`, `Microsoft YaHei`, `Noto Sans CJK SC`, sans-serif) — tight letter-spacing on headings, crisp 14px base body size, weight-driven hierarchy (`500`/`600`/`700`).
- **Numeric & Code Monospace:** `JetBrains Mono` with `font-variant-numeric: tabular-nums` enforced across all prices, percentages, stock tickers, backtest metrics, timestamps, and table columns so decimal points align vertically.
- **Banned:** `Inter`, generic classic serifs (`Times New Roman`, `Georgia`), and serif typography inside dashboards.

## 4. Component Stylings
- **Buttons:** Flat tactile controls with `6px` border radius, `1px` subtle borders, and subtle active press feedback (`translateY(1px)`). Primary CTA uses solid Institutional Cobalt (`#1D4ED8`) with pure white label; secondary actions use neutral surface with hairline border. Zero neon outer glows.
- **Cards & Containers:** Crisp `10px` rounded corners, `1px` Whisper Border (`#E2E8F0` / `#26303D`), minimal hairline elevation (`0 1px 2px rgba(17,24,39,0.04)`) rather than heavy blur shadows. Section headers align title left and context metadata/actions right.
- **Tables:** Institutional dense data tables (`36px` compact / `44px` standard row height), subtle tinted header row, sticky first identifier column and sticky action column on horizontal scroll, right-aligned monospace numbers, and inline click-activated info triggers (`ⓘ`).
- **Inputs & Forms:** Labels stacked cleanly above controls with `6px` radius, `34px–38px` compact height, crisp `1px` border, and Cobalt focus ring. Group related financial settings into titled fieldsets.
- **Loaders & Empty States:** Dimension-matched skeletal shimmer blocks instead of generic spinners; structured empty states explaining data prerequisites and offering direct action links.

## 5. Layout Principles
- **App Shell:** Fixed single-row Top Navigation Bar (`56px` height, `backdrop-blur`, `1px` bottom border) housing the lowercase `reversion` domain wordmark as the Home button on the left, 7 horizontal text navigation routes with a crisp active bottom underline in the center, and service health dot, theme toggle, and primary CTA pill (`开始分析`) on the right. Mobile viewports (`< 1024px`) collapse navigation into a slide-out drawer.
- **Homepage (`#/`):** Standalone gallery-grade landing page (`HomePage`) containing only the full-bleed 3D-perspective **Topographic Reversion Wave** Canvas Key Visual (`ReversionKeyVisual`, Stitch 1A-2 clean enlarged edition: 44 cobalt-to-slate contour rows + glowing cobalt equilibrium spine, zero axis ticks/labels) paired with an asymmetric bottom-left editorial lockup (`reversion` + one concise paragraph + link to `#/overview`). `#/overview` remains a dedicated Market Overview dashboard page.
- **Responsive Grid:** CSS Grid layouts with `1440px–1520px` max content width, asymmetric splits (`1.15fr / 0.85fr` or sidebar-form + main-workspace) where appropriate, collapsing cleanly to single column below `768px` with zero horizontal page overflow.

## 6. Motion & Interaction
- Crisp `150ms–200ms` cubic-bezier transitions for sidebar collapse, drawer slide-in, tab indicators, and table row hover highlights.
- Interactive ECharts visualizations with crosshair tooltips, data-zoom brushing, and smooth theme-synchronized re-rendering.
- All animations restricted to `transform` and `opacity`.

## 7. Anti-Patterns (Banned)
- No emojis anywhere in UI chrome, headings, or badges.
- No `Inter` font and no generic serif fonts.
- No pure `#000000` black surfaces and no AI purple/neon gradients or outer glows.
- No fabricated metrics or hardcoded placeholder statistics.
- No overlapping elements or unaligned decimal numbers in financial tables.
- No external CDN links (`fonts.googleapis.com`, `unpkg.com`, `cdn.jsdelivr.net`).
