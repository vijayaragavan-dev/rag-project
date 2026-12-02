# Frontend Testing Report (Task 11B)

## 1. Automated tests — executed

Command: `npm run test -- --reporter=dot`  
Result: **5 test files, 19 tests passed**, exit 0. Vitest 5.1.2, jsdom.

| File | Coverage |
| --- | --- |
| `api-client.test.ts` | Bearer header, typed response, error envelope (including snake_case `request_id`), 401 handler, network failure, `Retry-After` |
| `auth.test.tsx` | Protected route redirect, authenticated render, session-loading state |
| `documents.test.tsx` | Upload validation, accepted upload success, empty list, list rows/status, delete confirmation |
| `answers.test.tsx` | Grounded answer with citation link, insufficient-evidence response, safe error envelope, empty-question validation, unknown-label/raw-HTML safety |
| `responsive.test.tsx` | Mobile navigation toggle and labelled links |

All backend/Supabase interactions were mocked with `vi.fn()`. No test contacted a real provider.

## 2. Quality gates — executed

| Command | Result |
| --- | --- |
| `npm run lint` | passed, exit 0 |
| `npm run format:check` | all files formatted, exit 0 |
| `npm run typecheck` | strict TypeScript passed, exit 0 |
| `npm run build` | built in 6.57s, exit 0 |
| `npm audit` | 0 vulnerabilities, exit 0 |
| `npm audit --omit=dev` | 0 vulnerabilities, exit 0 |

Build output: CSS 15.16 kB (4.19 kB gzip); main JS 272.80 kB (87.09 kB gzip); AskPage chunk 132.33 kB (41.25 kB gzip); other chunks ≤11.67 kB.

## 3. Browser inspection — executed

Tool: Playwright MCP (installed/configured in the environment; no new MCP installed). A fake Supabase session was placed in localStorage using placeholder `VITE_SUPABASE_URL=https://demo.supabase.co` and `VITE_SUPABASE_PUBLISHABLE_KEY=sb_publishable_demo` passed only to the local dev process. No `.env` file was created. `window.fetch` was overridden in the browser session to return mocked API payloads.

| Page | Viewports | Evidence |
| --- | --- | --- |
| Sign-in | 1280×900, 375×812 | accessibility snapshot + `signin-mobile.png`; correct unconfigured-auth message; no overflow |
| Documents | 1280×900, 375×812 | `documents-desktop-mocked.png`, `documents-mobile.png`; table on desktop, stacked cards on mobile; status badge; no overflow (`scrollWidth === clientWidth`) |
| Ask | 1280×900, 375×812 | `ask-desktop.png`, `ask-mobile.png`; answer, linked `[S1]`, source panel; no overflow |

Console: after initial load without a backend, one expected `ERR_CONNECTION_REFUSED` for `http://localhost:8000/api/v1/documents?...` was observed. No React warnings, no uncaught exceptions, and no favicon 404 after adding the inline SVG icon. Browser-level interactions used mocks, not live integration.

## 4. Not executed

- No live Supabase Auth sign-in.
- No live backend API call.
- No live Storage signed URL.
- No live Gemini answer.
- No Lighthouse run; no Lighthouse score is claimed.
- No Playwright automated test suite (MCP browser inspection was used instead).

The frontend testing plan in `docs/frontend-integration/frontend-testing-plan.md` remains the authoritative list of future live/mocked scenarios. Items there not covered by the 19 automated tests remain planned.

## 5. Regressions

No backend test was rerun in Task 11B because no backend file changed. Existing Task 1–10 evidence remains in `report.txt`.
