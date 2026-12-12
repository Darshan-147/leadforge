import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { exchangeCodeForSession, createClient } = vi.hoisted(() => {
  const exchangeCodeForSession = vi.fn();
  return {
    exchangeCodeForSession,
    createClient: vi.fn(async () => ({
      auth: { exchangeCodeForSession },
    })),
  };
});

vi.mock("@/lib/supabase/server", () => ({ createClient }));

import { sanitizeNextPath } from "@/lib/auth-session";
import { GET } from "./route";

describe("sanitizeNextPath", () => {
  it("allows safe relative paths and rejects open redirects", () => {
    expect(sanitizeNextPath("/dashboard")).toBe("/dashboard");
    expect(sanitizeNextPath("/dashboard?tab=leads")).toBe("/dashboard?tab=leads");
    expect(sanitizeNextPath(null)).toBe("/dashboard");
    expect(sanitizeNextPath("https://evil.com")).toBe("/dashboard");
    expect(sanitizeNextPath("//evil.com")).toBe("/dashboard");
    expect(sanitizeNextPath("/\\evil.com")).toBe("/dashboard");
    expect(sanitizeNextPath("javascript:alert(1)")).toBe("/dashboard");
  });
});

describe("GET /auth/callback", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("exchanges the code and redirects to /dashboard", async () => {
    exchangeCodeForSession.mockResolvedValue({ error: null });
    const request = new NextRequest(
      "http://localhost:3000/auth/callback?code=auth-code-123&next=/dashboard",
    );

    const response = await GET(request);

    expect(exchangeCodeForSession).toHaveBeenCalledWith("auth-code-123");
    expect(response.status).toBe(307);
    expect(response.headers.get("location")).toBe(
      "http://localhost:3000/dashboard",
    );
  });

  it("sanitizes unsafe next parameter and redirects to /dashboard", async () => {
    exchangeCodeForSession.mockResolvedValue({ error: null });
    const request = new NextRequest(
      "http://localhost:3000/auth/callback?code=auth-code-123&next=https://evil.com",
    );

    const response = await GET(request);

    expect(response.headers.get("location")).toBe(
      "http://localhost:3000/dashboard",
    );
  });

  it("redirects to /login?error=oauth_failed when code is missing", async () => {
    const request = new NextRequest("http://localhost:3000/auth/callback");

    const response = await GET(request);

    expect(exchangeCodeForSession).not.toHaveBeenCalled();
    expect(response.status).toBe(307);
    expect(response.headers.get("location")).toBe(
      "http://localhost:3000/login?error=oauth_failed",
    );
  });

  it("redirects to /login?error=oauth_failed when exchangeCodeForSession fails", async () => {
    exchangeCodeForSession.mockResolvedValue({
      error: { message: "Invalid code" },
    });
    const request = new NextRequest(
      "http://localhost:3000/auth/callback?code=bad-code",
    );

    const response = await GET(request);

    expect(response.status).toBe(307);
    expect(response.headers.get("location")).toBe(
      "http://localhost:3000/login?error=oauth_failed",
    );
  });
});
