import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { useAuth } from "./AuthProvider";
import { AuthLayout } from "./AuthLayout";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/FormControls";
import { ErrorState } from "@/components/feedback/States";

export function SignInPage() {
  const { status, signIn, configured } = useAuth();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (status === "signedIn") {
    const destination =
      (location.state as { from?: string } | null)?.from ?? "/documents";
    return <Navigate to={destination} replace />;
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setBusy(true);
    try {
      await signIn(email.trim(), password);
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Sign-in failed. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout
      title="Sign in"
      description="Use your organisation account to access your documents."
      footer={
        <p className="text-sm text-subtle">
          New here?{" "}
          <Link
            className="font-medium text-accent hover:underline"
            to="/sign-up"
          >
            Create an account
          </Link>
        </p>
      }
    >
      {!configured ? (
        <div className="mt-6">
          <ErrorState message="Authentication is not configured. Set the public Supabase environment variables and restart the application." />
        </div>
      ) : (
        <form onSubmit={onSubmit} className="mt-6 space-y-4" noValidate>
          <Input
            id="email"
            label="Email address"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
          <Input
            id="password"
            label="Password"
            type={visible ? "text" : "password"}
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <button
            type="button"
            onClick={() => setVisible((value) => !value)}
            className="text-sm font-medium text-accent underline underline-offset-2"
            aria-pressed={visible}
          >
            {visible ? "Hide password" : "Show password"}
          </button>
          {error ? <ErrorState message={error} /> : null}
          <Button
            type="submit"
            variant="primary"
            loading={busy}
            disabled={busy}
            className="w-full"
          >
            {busy ? "Signing in…" : "Sign in"}
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
