import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { RequireAuth } from "@/features/auth/RequireAuth";
import { AppShell } from "@/components/layout/AppShell";
import { Skeleton } from "@/components/feedback/States";

const SignInPage = lazy(() =>
  import("@/features/auth/SignInPage").then((module) => ({
    default: module.SignInPage,
  })),
);
const SignUpPage = lazy(() =>
  import("@/features/auth/SignUpPage").then((module) => ({
    default: module.SignUpPage,
  })),
);
const DocumentsPage = lazy(() =>
  import("@/features/documents/DocumentsPage").then((module) => ({
    default: module.DocumentsPage,
  })),
);
const AskPage = lazy(() =>
  import("@/features/answers/AskPage").then((module) => ({
    default: module.AskPage,
  })),
);

function RouteFallback() {
  return (
    <div
      className="page-shell space-y-4 py-12"
      role="status"
      aria-live="polite"
    >
      <Skeleton className="h-8 w-56" />
      <Skeleton className="h-24 w-full" />
    </div>
  );
}

export function App() {
  return (
    <AuthProvider>
      <Suspense fallback={<RouteFallback />}>
        <Routes>
          <Route path="/sign-in" element={<SignInPage />} />
          <Route path="/sign-up" element={<SignUpPage />} />
          <Route
            path="/documents"
            element={
              <RequireAuth>
                <AppShell>
                  <DocumentsPage />
                </AppShell>
              </RequireAuth>
            }
          />
          <Route
            path="/ask"
            element={
              <RequireAuth>
                <AppShell>
                  <AskPage />
                </AppShell>
              </RequireAuth>
            }
          />
          <Route path="/" element={<Navigate to="/documents" replace />} />
          <Route path="*" element={<Navigate to="/documents" replace />} />
        </Routes>
      </Suspense>
    </AuthProvider>
  );
}
