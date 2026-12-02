# Browser Test Results (Task 12B)

Tool: **Playwright MCP** (existing integration; no MCP installed). Chrome DevTools MCP and ClawdCursor were available but not used for this task.

## 1. Pages and interactions executed

| Page | Action | Result |
| --- | --- | --- |
| `/sign-in` | entered synthetic email/password, clicked Sign in | redirected to `/documents`, email shown in shell |
| `/documents` | drag-and-drop `short-policy.pdf` | file selected, "Ready to upload" displayed |
| `/documents` | clicked Upload document | 201, toast "Upload received. Processing has started.", row `Queued` |
| `/documents` | after local ingestion | row became `Ready`, `2 chunks` shown |
| `/documents` | drag-and-drop `invalid.exe` | client validation message, upload button disabled |
| `/documents` | upload same PDF again | `409 duplicate_document` message "This document has already been uploaded." |
| `/documents` | clicked Download on ready document | backend signed URL requested; browser navigated to the fake host (expected with fake URL) |
| `/documents` | delete injection.txt via dialog | dialog trap worked; row removed; toast "Document deleted." |
| `/ask` | asked retention question | answer rendered with linked `[S1]` and source panel (score, document name) |
| `/ask` | asked holiday question | fixed insufficient-evidence message; no citations; `answerGenerated=false` |
| `/ask` | asked invalid-citation question | `502` envelope rendered with request ID and Try again |
| shell | clicked Sign out | redirected to `/sign-in` |

## 2. Responsive checks

`document.documentElement.scrollWidth === clientWidth` was verified at:

| Viewport | Documents | Ask |
| --- | --- | --- |
| 375 × 812 | pass (mobile top bar/drawer) | pass (mobile drawer used to navigate) |
| 768 × 1024 | pass | not separately screenshotted |
| 1280 × 900 | pass | pass |
| 1440 × 900 | pass | not separately screenshotted |

No horizontal overflow was observed. The desktop table transforms into stacked cards on mobile. The mobile navigation toggle opened a labelled navigation region with Documents/Ask links.

## 3. Console/network observations

- Early failed sign-in attempts produced CORS errors before the fake Auth server allowed `x-supabase-api-version`; fixed in the harness. After the fix, successful sign-in produced no new console errors.
- One expected `503` console entry corresponded to the deliberate invalid-citation test.
- The download click produced a navigation to the mocked `storage.test.local` URL; no real Storage request was made.
- No React warnings or uncaught exceptions were observed during successful flows.
- Browser Network log contained only `/api/v1/*` and local fake Auth endpoints; no direct Storage/PostgREST call.

## 4. Limitations

- The fake Supabase Auth server is not a real GoTrue implementation; it only supports the endpoints used by the browser flow.
- The fake Gemini provider is deterministic and does not validate real model behavior.
- Lighthouse was not run; no performance score is claimed.
- Full screen-reader audit was not performed; accessible names/roles were verified through Playwright snapshots.
