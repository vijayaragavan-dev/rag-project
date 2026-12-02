import { useEffect, useRef, useState, type ReactNode } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "@/features/auth/AuthProvider";
import { IconButton } from "@/components/ui/Button";

const links = [
  { to: "/documents", label: "Documents", hint: "Library" },
  { to: "/ask", label: "Ask", hint: "Grounded answers" },
];

function Mark() {
  return (
    <span
      aria-hidden="true"
      className="flex h-9 w-9 shrink-0 items-center justify-center rounded-sm bg-accent text-base font-semibold text-white"
    >
      K
    </span>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const { email, signOut } = useAuth();
  const navigate = useNavigate();
  const [menuOpen, setMenuOpen] = useState(false);
  const closeRef = useRef<HTMLButtonElement>(null);

  const handleSignOut = () => {
    setMenuOpen(false);
    void signOut().then(() => navigate("/sign-in"));
  };

  useEffect(() => {
    if (!menuOpen) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMenuOpen(false);
        document
          .querySelector<HTMLButtonElement>("header button[aria-expanded]")
          ?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = previousOverflow;
      document.removeEventListener("keydown", onKey);
    };
  }, [menuOpen]);

  const nav = (
    <nav aria-label="Primary" className="flex flex-col gap-1">
      {links.map((link) => (
        <NavLink
          key={link.to}
          to={link.to}
          onClick={() => setMenuOpen(false)}
          className={({ isActive }) =>
            `flex min-h-11 items-center justify-between rounded-sm px-3 py-2 text-base transition-colors ${
              isActive
                ? "bg-accentSoft text-accent font-semibold"
                : "text-subtle hover:bg-muted hover:text-ink"
            }`
          }
        >
          <span>{link.label}</span>
          <span className="hidden text-sm font-normal text-subtle lg:block">
            {link.hint}
          </span>
        </NavLink>
      ))}
    </nav>
  );

  const account = (
    <div className="mt-6 border-t border-line pt-4 text-sm">
      <p className="text-xs font-medium uppercase tracking-wide text-subtle">
        Account
      </p>
      <p className="mt-1 break-words text-ink" title={email ?? ""}>
        {email ?? "Signed-in user"}
      </p>
      <button
        type="button"
        onClick={handleSignOut}
        className="mt-3 flex min-h-11 w-full items-center rounded-sm border border-line bg-surface px-3 font-medium text-danger transition-colors hover:bg-danger/10"
      >
        Sign out
      </button>
    </div>
  );

  return (
    <div className="min-h-screen">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:bg-surface focus:px-4 focus:py-2 focus:text-accent"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-40 border-b border-line bg-canvas/95 px-4 py-3 backdrop-blur-none sm:px-6 lg:hidden">
        <div className="mx-auto flex max-w-workspace items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            <Mark />
            <span className="truncate font-semibold">Knowledge Workspace</span>
          </div>
          <IconButton
            label={menuOpen ? "Close navigation" : "Open navigation"}
            onClick={() => setMenuOpen((value) => !value)}
            aria-expanded={menuOpen}
            aria-controls="mobile-navigation"
            className="h-11 w-11 shrink-0"
          >
            <span aria-hidden="true">{menuOpen ? "×" : "☰"}</span>
          </IconButton>
        </div>
      </header>

      {menuOpen ? (
        <div
          className="fixed inset-0 z-50 bg-ink/30 lg:hidden"
          onClick={(event) => {
            if (event.target === event.currentTarget) setMenuOpen(false);
          }}
        >
          <div
            id="mobile-navigation"
            role="dialog"
            aria-modal="true"
            aria-label="Navigation menu"
            className="motion-panel absolute right-0 top-0 flex h-full w-[min(20rem,85vw)] flex-col overflow-y-auto border-l border-line bg-surface p-5 shadow-lg"
          >
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <Mark />
                <span className="font-semibold">Menu</span>
              </div>
              <button
                ref={closeRef}
                type="button"
                aria-label="Close navigation"
                onClick={() => {
                  setMenuOpen(false);
                  document
                    .querySelector<HTMLButtonElement>(
                      "header button[aria-expanded]",
                    )
                    ?.focus();
                }}
                className="flex h-11 w-11 items-center justify-center rounded-sm border border-line bg-surface text-xl"
              >
                ×
              </button>
            </div>
            <div className="mt-6">{nav}</div>
            {account}
          </div>
        </div>
      ) : null}

      <div className="flex min-h-screen">
        <aside className="hidden w-56 shrink-0 flex-col border-r border-line bg-surface/60 px-4 py-6 lg:flex">
          <div className="flex items-center gap-3 px-2">
            <Mark />
            <span className="text-base font-semibold leading-tight">
              Knowledge
              <br />
              Workspace
            </span>
          </div>
          <div className="mt-10">{nav}</div>
          <div className="mt-auto">{account}</div>
        </aside>

        <main id="main" className="min-w-0 flex-1 py-6 sm:py-8 lg:py-10">
          <div className="page-shell">{children}</div>
        </main>
      </div>
    </div>
  );
}
