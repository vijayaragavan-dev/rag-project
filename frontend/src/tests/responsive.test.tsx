import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "@/components/layout/AppShell";
import { Dialog } from "@/components/ui/Dialog";

vi.mock("@/features/auth/AuthProvider", () => ({
  useAuth: () => ({
    status: "signedIn",
    session: null,
    email: "user@example.com",
    configured: true,
    signIn: vi.fn(),
    signOut: vi.fn(),
  }),
}));

describe("responsive navigation", () => {
  it("opens and closes the mobile navigation with a labelled control", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <AppShell>
          <p>Child</p>
        </AppShell>
      </MemoryRouter>,
    );

    const toggle = screen.getByRole("button", { name: "Open navigation" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(
      screen.getAllByRole("button", { name: "Close navigation" })[0],
    ).toHaveAttribute("aria-expanded", "true");
    expect(
      screen.getAllByRole("navigation", { name: "Primary" }).length,
    ).toBeGreaterThan(0);
  });

  it("exposes account details and logout in the mobile drawer", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <AppShell>
          <p>Child</p>
        </AppShell>
      </MemoryRouter>,
    );

    await user.click(screen.getByRole("button", { name: "Open navigation" }));
    const drawer = screen.getByRole("dialog", { name: "Navigation menu" });
    expect(within(drawer).getByText("user@example.com")).toBeInTheDocument();
    expect(within(drawer).getByText("Account")).toBeInTheDocument();
    expect(
      within(drawer).getAllByRole("button", { name: "Sign out" }).length,
    ).toBeGreaterThan(0);
  });

  it("constrains dialogs to the viewport", () => {
    render(
      <Dialog
        open
        title="Delete document?"
        description="Check viewport fit"
        onConfirm={() => undefined}
        onCancel={() => undefined}
      />,
    );
    const dialog = screen.getByRole("dialog");
    expect(dialog.className).toContain("max-h-[calc(100vh-2rem)]");
    expect(dialog.className).toContain("overflow-y-auto");
  });

  it("keeps primary navigation links accessible by name", () => {
    render(
      <MemoryRouter>
        <AppShell>
          <p>Child</p>
        </AppShell>
      </MemoryRouter>,
    );
    expect(
      screen.getAllByRole("link", { name: /Documents/ }).length,
    ).toBeGreaterThan(0);
    expect(screen.getAllByRole("link", { name: /Ask/ }).length).toBeGreaterThan(
      0,
    );
  });
});
