# Task 12C.4 — Performance, Accessibility and Responsiveness Report

## 1. Backend performance measurements

Artifact: `docs/hardening/performance-probe.json`. Environment: local Windows host, containerized PostgreSQL 17 + pgvector 0.8.7, CPU-only MiniLM.

| Measurement | Result |
| --- | --- |
| Cold encode of 8 texts (includes model load) | 16032.1 ms |
| Warm encode of 2 texts | 39.4 ms |
| Vector search, 5 runs | 47.6, 10.6, 11.9, 12.7, 9.8 ms |
| Vector search median | 11.9 ms |

These are single-host observations, not throughput or production latency guarantees. The cold start cost reinforces one-model-per-process reuse; the repeated-initialization defect was fixed and regression-tested.

## 2. Frontend performance

Production build (unchanged identity, small increase from refresh logic):

- CSS 15.16 kB (4.19 kB gzip)
- main JS 273.21 kB (87.23 kB gzip)
- AskPage lazy chunk 132.33 kB (41.25 kB gzip)
- DocumentsPage 11.67 kB, SignInPage 2.14 kB, other chunks ≤3.91 kB

Route-level lazy loading retained. No heavy UI library, no images, no continuous animation, no blur/filters. Polling bounded (4 s, max 30, paused when hidden). AbortController cleanup and dialog listener cleanup verified in code.

## 3. Browser responsiveness

Playwright MCP verified `document.documentElement.scrollWidth === document.documentElement.clientWidth` at:

- 375 × 812 (documents and ask)
- 768 × 1024
- 1280 × 900
- 1440 × 900

Mobile top bar/drawer replaced the desktop rail; desktop table transforms to cards. No horizontal overflow observed.

## 4. Accessibility checks performed

- Semantic landmarks present (`header`, `aside`, `nav`, `main`); one `h1` per page.
- All form controls have labels or ARIA labels (DOM check: `labelled=true`).
- Keyboard Tab from page load focuses the "Skip to content" link; computed focus outline: 2 px solid `rgb(29,108,133)`.
- `prefers-reduced-motion: reduce` emulation applied; CSS disables transitions under that preference.
- Dialog focus trap and Escape handling implemented and exercised in Task 11B/12B tests.
- Status badges pair color with text labels.

This is not a complete screen-reader audit. Lighthouse was not run; no score is claimed.

## 5. Console and network

During successful Task 12B/12C browser flows: no React warnings or uncaught exceptions; network requests limited to `/api/v1/*` and local fake Auth endpoints. Expected 503/502 entries appeared only during deliberate failure tests.

## 6. Limitations

- No real-device testing.
- No axe/Lighthouse automated audit installed; DOM-level checks only.
- Performance numbers are from one disposable local environment.
