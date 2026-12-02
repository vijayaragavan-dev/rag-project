import type { ReactNode } from "react";

export function AuthLayout({
  title,
  description,
  children,
  footer,
}: {
  title: string;
  description: string;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <main className="min-h-screen bg-canvas px-4 py-8 sm:px-6 lg:px-8">
      <div className="mx-auto grid w-full max-w-5xl gap-10 py-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,420px)] lg:items-center lg:gap-16 lg:py-12">
        <section className="hidden lg:block" aria-hidden="true">
          <div className="flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-sm bg-accent text-lg font-semibold text-white">
              K
            </span>
            <div>
              <p className="text-base font-semibold leading-tight">
                Knowledge
                <br />
                Workspace
              </p>
              <p className="text-sm text-subtle">
                Private document intelligence
              </p>
            </div>
          </div>
          <div className="mt-12 border-t border-line pt-8">
            <p className="text-sm font-medium uppercase tracking-[0.12em] text-accent">
              Enterprise document intelligence
            </p>
            <h2 className="mt-3 max-w-md text-3xl font-semibold leading-tight tracking-tight text-ink">
              Ask questions. Get answers grounded in your own documents.
            </h2>
            <p className="mt-4 max-w-md text-base leading-relaxed text-subtle">
              Every answer is backed by retrieved source material, with
              citations you can inspect. Your documents stay private to your
              account.
            </p>
          </div>
        </section>

        <section className="panel w-full p-6 sm:p-8">
          <div className="mb-6 flex items-center gap-3 lg:hidden">
            <span className="flex h-9 w-9 items-center justify-center rounded-sm bg-accent text-base font-semibold text-white">
              K
            </span>
            <span className="font-semibold">Knowledge Workspace</span>
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-ink">
            {title}
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-subtle">
            {description}
          </p>
          {children}
          {footer ? (
            <div className="mt-6 border-t border-line pt-5">{footer}</div>
          ) : null}
        </section>
      </div>
    </main>
  );
}
