import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import SignupPage from "./page";

const replaceMock = vi.fn();
const refreshMock = vi.fn();
const getUserMock = vi.fn();
const signOutMock = vi.fn();
const signUpMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: replaceMock, refresh: refreshMock }),
}));

vi.mock("@/lib/supabase/client", () => ({
  createClient: () => ({
    auth: {
      getUser: getUserMock,
      signOut: signOutMock,
      signUp: signUpMock,
      signInWithOAuth: vi.fn().mockResolvedValue({ error: null }),
    },
  }),
}));

describe("SignupPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getUserMock.mockResolvedValue({ data: { user: null } });
    signOutMock.mockResolvedValue({ error: null });
    vi.stubGlobal("fetch", vi.fn());
  });

  it("validates email format and minimum password length before calling API", async () => {
    const user = userEvent.setup();
    render(<SignupPage />);

    const emailInput = screen.getByPlaceholderText("you@example.com");
    const passwordInput = screen.getByPlaceholderText("At least 6 characters");

    await user.type(emailInput, "invalid-email");
    await user.type(passwordInput, "123456");
    fireEvent.submit(emailInput.closest("form")!);

    expect(
      await screen.findByText(/please enter a valid email address/i),
    ).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();

    await user.clear(emailInput);
    await user.type(emailInput, "user@acme.com");
    await user.clear(passwordInput);
    await user.type(passwordInput, "123");
    fireEvent.submit(emailInput.closest("form")!);

    expect(
      await screen.findByText(/password must contain at least 6 characters/i),
    ).toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("shows domain validation error when email domain is rejected", async () => {
    const user = userEvent.setup();
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      json: async () => ({
        valid: false,
        message: "This email domain does not appear to exist.",
      }),
    } as Response);

    render(<SignupPage />);
    await user.type(screen.getByPlaceholderText("you@example.com"), "u@fake-domain.xyz");
    await user.type(screen.getByPlaceholderText("At least 6 characters"), "secret123");
    await user.click(screen.getByRole("button", { name: /create account/i }));

    expect(
      await screen.findByText(/this email domain does not appear to exist/i),
    ).toBeInTheDocument();
    expect(signUpMock).not.toHaveBeenCalled();
  });

  it("navigates to dashboard when signup returns an active session", async () => {
    const user = userEvent.setup();
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      json: async () => ({ valid: true }),
    } as Response);
    signUpMock.mockResolvedValue({
      data: { session: { access_token: "tok" } },
      error: null,
    });

    render(<SignupPage />);
    await user.type(screen.getByPlaceholderText("you@example.com"), "u@acme.com");
    await user.type(screen.getByPlaceholderText("At least 6 characters"), "secret123");
    await user.click(screen.getByRole("button", { name: /create account/i }));

    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/dashboard");
      expect(refreshMock).toHaveBeenCalled();
    });
  });

  it("shows confirmation message when signup succeeds without an immediate session", async () => {
    const user = userEvent.setup();
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      json: async () => ({ valid: true }),
    } as Response);
    signUpMock.mockResolvedValue({
      data: { session: null },
      error: null,
    });

    render(<SignupPage />);
    await user.type(screen.getByPlaceholderText("you@example.com"), "u@acme.com");
    await user.type(screen.getByPlaceholderText("At least 6 characters"), "secret123");
    await user.click(screen.getByRole("button", { name: /create account/i }));

    expect(
      await screen.findByText(/your account was created/i),
    ).toBeInTheDocument();
  });

  it("shows Supabase signup errors and signs out expired sessions on mount", async () => {
    const expired = new Date(Date.now() - 25 * 60 * 60 * 1000).toISOString();
    getUserMock.mockResolvedValue({
      data: { user: { id: "u1", last_sign_in_at: expired } },
    });

    const user = userEvent.setup();
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      json: async () => ({ valid: true }),
    } as Response);
    signUpMock.mockResolvedValue({
      data: { session: null },
      error: { message: "User already registered" },
    });

    render(<SignupPage />);
    await waitFor(() => {
      expect(signOutMock).toHaveBeenCalled();
    });

    await user.type(screen.getByPlaceholderText("you@example.com"), "u@acme.com");
    await user.type(screen.getByPlaceholderText("At least 6 characters"), "secret123");
    await user.click(screen.getByRole("button", { name: /create account/i }));

    expect(await screen.findByText("User already registered")).toBeInTheDocument();
  });
});
