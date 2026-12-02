---
name: React Development
description: "Use when implementing or reviewing the React/TypeScript/Tailwind frontend, including upload flows, document lists, chat, citations, API clients, loading/error/empty states, accessibility, or responsive layout."
---

# React Development

## Purpose

Build a clear, accessible React frontend for uploading documents, managing them, asking questions, and reading grounded answers with citations. The UI must reflect backend state honestly, including loading, processing, failure, and insufficient-evidence states.

## When to use

- Building or changing upload, document list, chat, or citation components.
- Integrating the frontend with the backend API or Supabase Auth.
- Adding loading, empty, error, disabled, or retry states.
- Improving accessibility, responsiveness, or keyboard support.
- Reviewing frontend security, state management, or API typing.
- Writing component or end-to-end tests.

## Required workflow

1. **Read the API contract.** Identify endpoints, request/response types, auth requirements, error codes, and the citation shape.
2. **Define states before markup.** List loading, empty, error, success, disabled, and edge states for every data-driven view.
3. **Build the typed API client.** Normalize errors and attach the auth token in one place.
4. **Implement feature components.** Keep upload logic in `features/documents/`, chat logic in `features/chat/`, and shared presentational components in `components/`.
5. **Handle accessibility and responsiveness.** Keyboard, focus, labels, live regions, mobile layout.
6. **Test.** Component tests for critical states; typecheck, lint, and build.
7. **Report.** List components, states, commands, and remaining risks.

## Recommended structure

```text
frontend/src/
  api/
    client.ts
    documents.ts
    chat.ts
  components/
    Button.tsx
    EmptyState.tsx
    ErrorMessage.tsx
  features/
    documents/
      DocumentUpload.tsx
      DocumentList.tsx
      useDocuments.ts
    chat/
      ChatPanel.tsx
      MessageList.tsx
      CitationList.tsx
      useChat.ts
  hooks/
  lib/
  types/
    api.ts
  App.tsx
  main.tsx
```

Keep shared API types in `types/api.ts` or generate them from OpenAPI. Do not duplicate the same response shape in multiple components.

## Recommended implementation practices

### TypeScript and state

- Enable `strict` mode. Do not use `any`; use `unknown` and narrow.
- Type every API request and response. Use discriminated unions for UI state where it prevents invalid combinations.
- Keep server state, form state, and transient UI state separate. Do not copy server data into multiple stores.
- Start with React state/context and native forms. Add TanStack Query, a form library, or a state manager only when the simpler approach causes real duplication or bugs.
- Use `AbortController` for requests that can become stale: chat sends, document polling, search.
- Derive values instead of storing them twice.

### API client

```ts
export type ApiError = {
  status: number;
  code: string;
  message: string;
  requestId?: string;
};

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(`${import.meta.env.VITE_API_BASE_URL}${path}`, {
    ...init,
    signal,
    headers: {
      ...(init.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...init.headers,
    },
  });

  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw {
      status: response.status,
      code: body?.error?.code ?? "request_failed",
      message: body?.error?.message ?? "The request failed.",
      requestId: body?.error?.request_id,
    } satisfies ApiError;
  }

  return response.json() as Promise<T>;
}
```

- Attach the Supabase access token in the client or a wrapper, not in every component.
- Handle `401` by refreshing the session or redirecting to sign-in. Handle `403` as a permission/ownership error, not a generic failure.
- Do not retry non-idempotent requests automatically.
- Never put the Supabase service-role key or Gemini key in frontend code or `VITE_*` variables.

### Upload UI

- Provide a file picker and drag-and-drop. Both must be keyboard accessible.
- Accept `.pdf`, `.docx`, and `.txt`; display the accepted types and size limit.
- Validate type and size client-side as a hint. The server is authoritative.
- Show per-file state: selected, uploading, processing, ready, failed, cancelled.
- Show real progress when available; otherwise show an indeterminate state. Do not fake percentages.
- Allow retry and removal. Handle duplicate files, network failure, `413`, `415`, and `422`.
- After upload, poll document status until `ready` or `failed`; stop on unmount and on terminal status.
- Display the server's error message, not a generic "upload failed" when a specific reason exists.

### Chat UI

- Show message history with user/assistant roles and timestamps.
- Disable send while a request is in flight; allow cancel if the API supports it.
- Keep the user's question visible on error and offer retry.
- Provide an empty state with example questions.
- Render Markdown with a sanitizer. Never use unsanitized `dangerouslySetInnerHTML`.
- Render citations as inline chips and a source panel with document name, page/section, snippet, and score.
- If the answer says the context is insufficient, present that clearly. Do not hide it behind a generic error.
- Auto-scroll only when the user is near the bottom. Do not fight manual scrolling.
- For streaming, render partial text and handle a final error event without losing the partial answer.

### Citations

```ts
export type Citation = {
  documentId: string;
  chunkId: string;
  documentName: string;
  pageStart: number | null;
  pageEnd: number | null;
  section: string | null;
  snippet: string;
  score: number;
};
```

- Treat citation text as untrusted. Render it as text, not HTML.
- Link a citation to the source panel or document view. Do not fabricate page numbers if they are null.
- Show the snippet that supports the answer, not the entire document.
- If a citation is missing metadata, render a safe fallback rather than guessing.

### Accessibility

- Use semantic HTML: `button`, `form`, `label`, `main`, `nav`, headings in order.
- Every input has a label. Every icon-only button has an accessible name.
- Visible focus styles. Do not remove outlines without a replacement.
- Keyboard support for upload, chat, citation panel, dialogs, and menus.
- Use `aria-live` for upload status and new assistant messages where appropriate.
- Maintain readable contrast and touch target sizes.
- Respect `prefers-reduced-motion`.
- Test with keyboard only and at mobile width.

### Responsive layout

- Design mobile-first. Avoid fixed widths that cause horizontal overflow.
- Keep the chat input reachable on small screens.
- Citation panels should be drawers or stacked sections on mobile, not off-screen.
- Test at 360px, 768px, and 1280px widths.

## Common mistakes to avoid

- `any` or untyped API responses.
- Missing loading, empty, error, or disabled states.
- Fake upload progress.
- Polling forever after a terminal status.
- Auto-scrolling while the user is reading earlier messages.
- Rendering Markdown or citation snippets with unsanitized HTML.
- Exposing server secrets in `VITE_*` variables.
- Storing the service-role key or Gemini key in the browser.
- Adding a heavy UI/state library before the simple approach is insufficient.
- Changing the API contract in the frontend without backend agreement.
- Ignoring keyboard access for drag-and-drop.
- Assuming the backend returns fields the contract does not define.

## Security considerations

- Treat all document text, answers, and citations as untrusted. Sanitize Markdown and never inject raw HTML.
- Do not put secrets in frontend code, source maps, or build-time variables. `VITE_*` values are public.
- Use the Supabase anon key and a user session only. The service-role key stays on the server.
- Prefer the Supabase client's session storage over custom `localStorage` token handling.
- Be careful with open redirects and `target="_blank"` links; use `rel="noopener noreferrer"`.
- If cookies are used, consider CSRF protections; if bearer tokens are used, keep them out of URLs and logs.
- Do not log answers, document text, or tokens to the console in production.

## Testing and verification

- Component tests for upload states, empty document list, chat loading/error, citation rendering, and form validation.
- Mock the API client; do not call the real backend in unit tests.
- Test keyboard interaction for upload and citation panels.
- Test that an API error renders the server's message and a retry path.
- Run `npm run typecheck`, `npm run lint`, and `npm run build`.
- Add a Playwright test for upload -> ask -> citation once the app is runnable.
- Report exact commands and results. A successful build is not proof that the flow works.

## Integration with other components

- **fastapi-development** defines the API contract, error envelope, auth, and upload limits.
- **rag-development** and **gemini-integration** define the answer and citation shape.
- **document-processing** defines supported formats and processing errors.
- **testing-and-security** reviews XSS, token handling, and accessibility.
