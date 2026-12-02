# Design System — Enterprise AI Knowledge Assistant

**Status: implemented design direction, derived from Task 11A reconnaissance.**

## 1. Direction exploration

Two distinct directions were considered before implementation.

### Direction A — "Editorial Ledger"

A warm, paper-like workspace: off-white canvas, deep ink typography, navy/teal accent, hairline borders, tabular document rows, restrained status colors, and editorial spacing. Navigation is a slim left rail on desktop and a compact top bar on mobile. The feel is a precision document-intelligence tool, not an AI marketing site.

- Strengths: high readability for long document names and answer text; natural fit for tables and citations; distinctive without decorative noise; ages well; excellent contrast.
- Weaknesses: less visually "spectacular" than dark dashboards; requires careful spacing to feel premium.

### Direction B — "Control Room"

Dark slate canvas, dense data grid, muted teal highlights, compact typography, bordered panels with subtle luminance changes.

- Strengths: strong enterprise-ops impression; dense information display.
- Weaknesses: long-form answer reading is more tiring; dark text on dark surfaces risks contrast issues; common in generic AI dashboards; harder to keep distinctive without gimmicks.

**Selected: Direction A — Editorial Ledger.** It best fits a document-intelligence workspace where users read, compare, and cite source material. It avoids the generic purple/blue gradient and glassmorphism patterns explicitly discouraged by the task, and it supports accessibility and performance.

## 2. Foundations / tokens

Implemented as CSS custom properties in `src/styles/tokens.css` and Tailwind theme extensions.

| Token | Value | Use |
| --- | --- | --- |
| `--canvas` | `#F5F3EE` | application background |
| `--surface` | `#FFFFFF` | cards, panels, table surface |
| `--surface-muted` | `#EDEAE2` | subtle strata, hover |
| `--ink` | `#1B2127` | primary text |
| `--ink-muted` | `#5B6570` | secondary text |
| `--line` | `#D9D4C9` | borders, dividers |
| `--accent` | `#0E4C5C` | primary action, active nav |
| `--accent-strong` | `#093846` | hover/pressed |
| `--accent-soft` | `#E3EEF0` | selected rows, focus wash |
| `--success` | `#1F6B4F` | ready state |
| `--warning` | `#8A5A00` | processing/pending |
| `--danger` | `#A12B2B` | failed/error |
| `--focus` | `#1D6C85` | focus ring |

Type: system UI sans stack (no network font fetch), with `font-variant-numeric: tabular-nums` for dates, sizes, and scores. Scale: 12/13/14/16/18/24/30 px. Weights: 400/500/600/700.

Spacing scale: 4, 8, 12, 16, 24, 32, 48 px. Radius: 2/4/8 px (restrained). Shadows: none by default; one subtle elevation for dialogs only. Breakpoints: 320 (base), 640, 768, 1024, 1280.

Z-index: base 0, sticky header 20, dropdown 30, dialog 40, toast 50.

Focus: 2 px solid `--focus` ring with 2 px offset on every interactive element; never removed.

## 3. Component vocabulary

- `Button` variants: primary (accent fill), secondary (bordered), ghost (text only), danger. Sizes: sm/md. All support disabled and loading states.
- `Input`, `Textarea`, `Select`: bordered, labelled, error text via `aria-describedby`.
- `StatusBadge`: dot + label + text; color never sole indicator.
- `Panel`: white surface with 1 px `--line` border, optional header rule.
- `DataTable`: bordered rows, tabular numerals, mobile card transformation.
- `Skeleton`: muted surface blocks with fixed dimensions to prevent layout shift.
- `EmptyState`, `ErrorState`: concise copy + one primary action.
- `Dialog`: native `<dialog>` style behavior with focus trap and Escape close.
- `Toast`: bottom-right status messages, auto-dismiss, no sensitive content.
- `UploadDropzone`: dashed border, keyboard-accessible label, hidden input triggered by button.
- `CitationRef`: inline `[S1]` chip linking to the source panel.

## 4. Layout system

- Desktop: slim 216 px left rail (logo, workspace links, user menu), content max-width 1180 px with 32 px gutters.
- Tablet: rail collapses to icon strip; content full width with 24 px gutters.
- Mobile: top bar with app name and menu button; drawer navigation; content 16 px gutters, no horizontal overflow.
- Consistent page header: eyebrow, title, one-line description, primary action on the right (stacked on mobile).

## 5. Motion and performance

- Transitions: 120–160 ms for hover/focus; no continuous decorative animation.
- `prefers-reduced-motion` disables transitions and skeletons' pulse.
- No gradients, blur filters, backdrop effects, hero images, charts, or decorative icons.
- Icons are inline SVG with `currentColor`.

## 6. Rationale summary

The system intentionally looks like a document workspace: dense where data demands it, calm where reading demands it. Status colors are meaningful and backed by text labels. The restrained palette and small component vocabulary keep the implementation fast, maintainable, and accessible.
