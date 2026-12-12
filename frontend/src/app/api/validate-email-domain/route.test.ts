// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from "vitest";
import { POST } from "./route";

const resolveMxMock = vi.fn();
const resolve4Mock = vi.fn();
const resolve6Mock = vi.fn();

vi.mock("node:dns/promises", async (importOriginal) => {
  const actual = await importOriginal<typeof import("node:dns/promises")>();
  return {
    ...actual,
    default: {
      ...actual,
      resolveMx: (...args: unknown[]) => resolveMxMock(...args),
      resolve4: (...args: unknown[]) => resolve4Mock(...args),
      resolve6: (...args: unknown[]) => resolve6Mock(...args),
    },
    resolveMx: (...args: unknown[]) => resolveMxMock(...args),
    resolve4: (...args: unknown[]) => resolve4Mock(...args),
    resolve6: (...args: unknown[]) => resolve6Mock(...args),
  };
});

function makeRequest(body: unknown) {
  return new Request("http://localhost:3000/api/validate-email-domain", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

describe("POST /api/validate-email-domain", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("rejects malformed email addresses without DNS lookups", async () => {
    const res = await POST(makeRequest({ email: "not-an-email" }));
    const data = await res.json();
    expect(res.status).toBe(200);
    expect(data.valid).toBe(false);
    expect(resolveMxMock).not.toHaveBeenCalled();
  });

  it("rejects invalid domain label formats", async () => {
    const res = await POST(makeRequest({ email: "user@-bad-.com" }));
    const data = await res.json();
    expect(data.valid).toBe(false);
    expect(resolveMxMock).not.toHaveBeenCalled();
  });

  it("accepts domain when MX records exist", async () => {
    resolveMxMock.mockResolvedValue([{ exchange: "mx.acme.com", priority: 10 }]);
    const res = await POST(makeRequest({ email: "founder@acme.com" }));
    const data = await res.json();
    expect(data.valid).toBe(true);
    expect(resolveMxMock).toHaveBeenCalledWith("acme.com");
  });

  it("falls back to A/AAAA records when MX is empty", async () => {
    resolveMxMock.mockRejectedValue(new Error("ENODATA"));
    resolve4Mock.mockResolvedValue(["93.184.216.34"]);
    const res = await POST(makeRequest({ email: "hello@example.com" }));
    const data = await res.json();
    expect(data.valid).toBe(true);
  });

  it("rejects domain when no MX, A, or AAAA records exist", async () => {
    resolveMxMock.mockRejectedValue(new Error("ENOTFOUND"));
    resolve4Mock.mockRejectedValue(new Error("ENOTFOUND"));
    resolve6Mock.mockRejectedValue(new Error("ENOTFOUND"));
    const res = await POST(makeRequest({ email: "user@nonexistent-xyz-123.com" }));
    const data = await res.json();
    expect(data.valid).toBe(false);
    expect(data.message).toMatch(/does not appear to exist/i);
  });

  it("returns 400 when request body is invalid JSON", async () => {
    const res = await POST(makeRequest("{bad json"));
    const data = await res.json();
    expect(res.status).toBe(400);
    expect(data.valid).toBe(false);
  });
});
