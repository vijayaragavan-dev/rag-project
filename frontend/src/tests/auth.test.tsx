import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { RequireAuth } from "@/features/auth/RequireAuth";

vi.mock("@/features/auth/AuthProvider", () => ({
  useAuth: () => ({
    status: mockStatus,
    session: null,
    email: "user@example.com",
    configured: true,
    signIn: vi.fn(),
    signOut: vi.fn(),
  }),
}));

let mockStatus: "loading" | "signedIn" | "signedOut" = "signedOut";

function renderGuard() {
  return render(
    <MemoryRouter initialEntries={["/documents"]}>
      <Routes>
        <Route path="/sign-in" element={<p>Sign-in page</p>} />
        <Route
          path="/documents"
          element={
            <RequireAuth>
              <p>Protected content</p>
            </RequireAuth>
          }
        />
      </Routes>
    </MemoryRouter>,
  );
}

describe("RequireAuth", () => {
  it("redirects signed-out users to sign-in", async () => {
    mockStatus = "signedOut";
    renderGuard();
    expect(await screen.findByText("Sign-in page")).toBeInTheDocument();
    expect(screen.queryByText("Protected content")).not.toBeInTheDocument();
  });

  it("renders protected content for authenticated users", () => {
    mockStatus = "signedIn";
    renderGuard();
    expect(screen.getByText("Protected content")).toBeInTheDocument();
  });

  it("shows a loading state while the session is restored", () => {
    mockStatus = "loading";
    renderGuard();
    expect(screen.getByRole("status")).toBeInTheDocument();
  });
});
