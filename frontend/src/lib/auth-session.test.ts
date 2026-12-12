import { describe, expect, it } from "vitest";
import {
  SESSION_MAX_AGE_MS,
  getRemainingSessionMs,
  isSessionExpired,
} from "./auth-session";

describe("auth-session", () => {
  it("treats missing or invalid timestamps as expired", () => {
    expect(isSessionExpired(undefined, 1_000_000)).toBe(true);
    expect(isSessionExpired(null, 1_000_000)).toBe(true);
    expect(isSessionExpired("invalid-date", 1_000_000)).toBe(true);
    expect(getRemainingSessionMs(null, 1_000_000)).toBe(0);
  });

  it("expires sessions at and after 24 hours", () => {
    const signedInAt = "2026-12-11T08:00:00.000Z";
    const signedInMs = Date.parse(signedInAt);

    expect(isSessionExpired(signedInAt, signedInMs + SESSION_MAX_AGE_MS - 1)).toBe(false);
    expect(isSessionExpired(signedInAt, signedInMs + SESSION_MAX_AGE_MS)).toBe(true);
    expect(isSessionExpired(signedInAt, signedInMs + SESSION_MAX_AGE_MS + 60_000)).toBe(true);
    expect(getRemainingSessionMs(signedInAt, signedInMs + 60_000)).toBe(
      SESSION_MAX_AGE_MS - 60_000,
    );
  });
});
