import React from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { auth, createClient } = vi.hoisted(() => {
  const auth = {
    signInWithOAuth: vi.fn(),
  };
  return {
    auth,
    createClient: vi.fn(() => ({ auth })),
  };
});

vi.mock("@/lib/supabase/client", () => ({ createClient }));

import { SocialAuthButtons } from "./social-auth-buttons";

describe("SocialAuthButtons", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("initiates Google OAuth with /auth/callback?next=/dashboard and shows loading state", async () => {
    let resolveOAuth!: (value: { error: null }) => void;
    auth.signInWithOAuth.mockReturnValue(
      new Promise((resolve) => {
        resolveOAuth = resolve;
      }),
    );

    render(<SocialAuthButtons />);
    const button = screen.getByRole("button", { name: "Continue with Google" });
    await userEvent.click(button);

    expect(auth.signInWithOAuth).toHaveBeenCalledWith({
      provider: "google",
      options: {
        redirectTo: `${window.location.origin}/auth/callback?next=%2Fdashboard`,
      },
    });
    expect(
      screen.getByRole("button", { name: "Connecting to Google..." }),
    ).toBeDisabled();

    resolveOAuth({ error: null });
  });

  it("displays an error message and re-enables the button if OAuth fails", async () => {
    auth.signInWithOAuth.mockResolvedValue({
      error: { message: "OAuth provider is disabled" },
    });

    render(<SocialAuthButtons />);
    await userEvent.click(
      screen.getByRole("button", { name: "Continue with Google" }),
    );

    expect(
      await screen.findByText("OAuth provider is disabled"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Continue with Google" }),
    ).toBeEnabled();
  });
});
