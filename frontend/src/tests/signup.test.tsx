import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SignUpPage } from "@/features/auth/SignUpPage";

const signUp = vi.fn();

vi.mock("@/features/auth/AuthProvider", () => ({
  useAuth: () => ({
    status: "signedOut",
    session: null,
    email: null,
    configured: true,
    signIn: vi.fn(),
    signUp,
    signOut: vi.fn(),
  }),
}));

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/sign-up"]}>
      <SignUpPage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  signUp.mockResolvedValue({
    needsConfirmation: false,
    email: "new@example.com",
  });
});

describe("SignUpPage", () => {
  it("validates required fields before calling signUp", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(
      await screen.findByText("Enter your full name."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Enter a valid email address."),
    ).toBeInTheDocument();
    expect(signUp).not.toHaveBeenCalled();
  });

  it("rejects mismatched passwords", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.type(screen.getByLabelText("Full name"), "New User");
    await user.type(screen.getByLabelText("Email address"), "new@example.com");
    await user.type(screen.getByLabelText("Password"), "password1");
    await user.type(screen.getByLabelText("Confirm password"), "password2");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(
      await screen.findByText("Passwords do not match."),
    ).toBeInTheDocument();
    expect(signUp).not.toHaveBeenCalled();
  });

  it("registers a new user and enters the application when a session is returned", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.type(screen.getByLabelText("Full name"), "New User");
    await user.type(screen.getByLabelText("Email address"), "new@example.com");
    await user.type(screen.getByLabelText("Password"), "password1");
    await user.type(screen.getByLabelText("Confirm password"), "password1");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(signUp).toHaveBeenCalledWith(
      "new@example.com",
      "password1",
      "New User",
    );
  });

  it("shows confirmation pending when no session is returned", async () => {
    signUp.mockResolvedValueOnce({
      needsConfirmation: true,
      email: "confirm-user@example.com",
    });
    const user = userEvent.setup();
    renderPage();
    await user.type(screen.getByLabelText("Full name"), "New User");
    await user.type(
      screen.getByLabelText("Email address"),
      "confirm-user@example.com",
    );
    await user.type(screen.getByLabelText("Password"), "password1");
    await user.type(screen.getByLabelText("Confirm password"), "password1");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Check your email")).toBeInTheDocument();
    expect(screen.getByText(/confirm-user@example.com/)).toBeInTheDocument();
  });

  it("maps duplicate email errors to a safe message", async () => {
    signUp.mockRejectedValueOnce(new Error("User already registered"));
    const user = userEvent.setup();
    renderPage();
    await user.type(screen.getByLabelText("Full name"), "New User");
    await user.type(screen.getByLabelText("Email address"), "new@example.com");
    await user.type(screen.getByLabelText("Password"), "password1");
    await user.type(screen.getByLabelText("Confirm password"), "password1");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(
      await screen.findByText(
        "An account with this email already exists. Sign in instead.",
      ),
    ).toBeInTheDocument();
  });

  it("toggles password visibility", async () => {
    const user = userEvent.setup();
    renderPage();
    const password = screen.getByLabelText("Password") as HTMLInputElement;
    expect(password.type).toBe("password");
    await user.click(screen.getByRole("button", { name: "Show passwords" }));
    expect(password.type).toBe("text");
  });
});
