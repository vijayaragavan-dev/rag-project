import { useState, type FormEvent } from "react";
import { Link, Navigate } from "react-router-dom";
import { useAuth } from "./AuthProvider";
import { AuthLayout } from "./AuthLayout";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/FormControls";
import { ErrorState } from "@/components/feedback/States";

function friendlyError(caught: unknown): string {
  const message = caught instanceof Error ? caught.message : "";
  const lower = message.toLowerCase();
  if (lower.includes("already registered") || lower.includes("duplicate")) {
    return "An account with this email already exists. Sign in instead.";
  }
  if (
    lower.includes("password") &&
    (lower.includes("weak") || lower.includes("short"))
  ) {
    return "This password is too weak. Use at least 8 characters with a number.";
  }
  if (lower.includes("fetch") || lower.includes("network")) {
    return "We could not reach the authentication service. Please try again.";
  }
  return message || "Registration failed. Please try again.";
}

export function SignUpPage() {
  const { status, signUp, configured } = useAuth();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [pendingEmail, setPendingEmail] = useState<string | null>(null);

  if (status === "signedIn") return <Navigate to="/documents" replace />;

  function validate(): boolean {
    const next: Record<string, string> = {};
    if (fullName.trim().length < 2) next.fullName = "Enter your full name.";
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim()))
      next.email = "Enter a valid email address.";
    if (password.length < 8 || !/\d/.test(password))
      next.password = "Use at least 8 characters and one number.";
    if (confirm !== password) next.confirm = "Passwords do not match.";
    setFieldErrors(next);
    return Object.keys(next).length === 0;
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !validate()) return;
    setBusy(true);
    setError(null);
    try {
      const result = await signUp(email.trim(), password, fullName.trim());
      if (result.needsConfirmation) setPendingEmail(result.email);
    } catch (caught) {
      setError(friendlyError(caught));
    } finally {
      setBusy(false);
    }
  }

  if (pendingEmail) {
    return (
      <AuthLayout
        title="Check your email"
        description="We sent a confirmation link to complete your registration."
        footer={
          <p className="text-sm text-subtle">
            <Link
              className="font-medium text-accent hover:underline"
              to="/sign-in"
            >
              Back to sign in
            </Link>
          </p>
        }
      >
        <div className="mt-6 border-l-2 border-accent bg-accentSoft/50 px-4 py-3">
          <p className="text-base text-ink">
            Confirmation sent to <strong>{pendingEmail}</strong>.
          </p>
          <p className="mt-1 text-sm text-subtle">
            Open the link in your email to activate the account. This page does
            not grant access until confirmation is complete.
          </p>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Create your account"
      description="Register to upload documents and ask grounded questions."
      footer={
        <p className="text-sm text-subtle">
          Already registered?{" "}
          <Link
            className="font-medium text-accent hover:underline"
            to="/sign-in"
          >
            Sign in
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
            id="full-name"
            label="Full name"
            autoComplete="name"
            value={fullName}
            onChange={(event) => setFullName(event.target.value)}
            error={fieldErrors.fullName}
            required
          />
          <Input
            id="email"
            label="Email address"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            error={fieldErrors.email}
            required
          />
          <div className="space-y-1">
            <Input
              id="password"
              label="Password"
              type={visible ? "text" : "password"}
              autoComplete="new-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              error={fieldErrors.password}
              hint="At least 8 characters and one number."
              required
            />
          </div>
          <Input
            id="confirm-password"
            label="Confirm password"
            type={visible ? "text" : "password"}
            autoComplete="new-password"
            value={confirm}
            onChange={(event) => setConfirm(event.target.value)}
            error={fieldErrors.confirm}
            required
          />
          <button
            type="button"
            onClick={() => setVisible((value) => !value)}
            className="text-sm font-medium text-accent underline underline-offset-2"
            aria-pressed={visible}
          >
            {visible ? "Hide passwords" : "Show passwords"}
          </button>
          {error ? <ErrorState message={error} /> : null}
          <Button
            type="submit"
            variant="primary"
            loading={busy}
            disabled={busy}
            className="w-full"
          >
            {busy ? "Creating account…" : "Create account"}
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
