// @vitest-environment node
import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { middleware } from "./middleware";

const getUserMock = vi.fn();
const signOutMock = vi.fn();

vi.mock("@supabase/ssr", () => ({
  createServerClient: vi.fn(() => ({
    auth: {
      getUser: getUserMock,
      signOut: signOutMock,
    },
  })),
}));

describe("middleware", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    process.env.NEXT_PUBLIC_SUPABASE_URL = "https://example.supabase.co";
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY = "sb_publishable_test";
    signOutMock.mockResolvedValue({ error: null });
  });

  it("passes through when Supabase env vars are missing", async () => {
    delete process.env.NEXT_PUBLIC_SUPABASE_URL;
    const req = new NextRequest("http://localhost:3000/dashboard");
    const res = await middleware(req);
    expect(res.status).toBe(200);
    expect(getUserMock).not.toHaveBeenCalled();
  });

  it("redirects unauthenticated requests to /dashboard to /login", async () => {
    getUserMock.mockResolvedValue({ data: { user: null } });
    const req = new NextRequest("http://localhost:3000/dashboard");
    const res = await middleware(req);
    expect(res.status).toBe(307);
    expect(res.headers.get("location")).toBe("http://localhost:3000/login");
  });

  it("allows authenticated user with fresh session to access /dashboard", async () => {
    getUserMock.mockResolvedValue({
      data: {
        user: {
          id: "user-1",
          last_sign_in_at: new Date().toISOString(),
        },
      },
    });
    const req = new NextRequest("http://localhost:3000/dashboard");
    const res = await middleware(req);
    expect(res.status).toBe(200);
    expect(signOutMock).not.toHaveBeenCalled();
  });

  it("signs out and redirects expired session on protected path", async () => {
    const expired = new Date(Date.now() - 25 * 60 * 60 * 1000).toISOString();
    getUserMock.mockResolvedValue({
      data: { user: { id: "user-1", last_sign_in_at: expired } },
    });
    const req = new NextRequest("http://localhost:3000/dashboard");
    const res = await middleware(req);
    expect(signOutMock).toHaveBeenCalledTimes(1);
    expect(res.status).toBe(307);
    expect(res.headers.get("location")).toBe(
      "http://localhost:3000/login?reason=session_expired",
    );
  });

  it("signs out expired session on public auth path without redirecting", async () => {
    const expired = new Date(Date.now() - 25 * 60 * 60 * 1000).toISOString();
    getUserMock.mockResolvedValue({
      data: { user: { id: "user-1", last_sign_in_at: expired } },
    });
    const req = new NextRequest("http://localhost:3000/login");
    const res = await middleware(req);
    expect(signOutMock).toHaveBeenCalledTimes(1);
    expect(res.status).toBe(200);
  });
});
