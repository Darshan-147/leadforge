export const SESSION_MAX_AGE_MS = 24 * 60 * 60 * 1000;

export function isSessionExpired(
  lastSignInAt?: string | null,
  nowMs: number = Date.now(),
): boolean {
  if (!lastSignInAt) return true;
  const signedInMs = Date.parse(lastSignInAt);
  if (Number.isNaN(signedInMs)) return true;
  return nowMs - signedInMs >= SESSION_MAX_AGE_MS;
}

export function getRemainingSessionMs(
  lastSignInAt?: string | null,
  nowMs: number = Date.now(),
): number {
  if (!lastSignInAt) return 0;
  const signedInMs = Date.parse(lastSignInAt);
  if (Number.isNaN(signedInMs)) return 0;
  return Math.max(0, SESSION_MAX_AGE_MS - (nowMs - signedInMs));
}

export function sanitizeNextPath(
  next: string | null,
  fallback: string = "/dashboard",
): string {
  if (!next) return fallback;
  const trimmed = next.trim();
  if (
    !trimmed.startsWith("/") ||
    trimmed.startsWith("//") ||
    trimmed.includes("\\")
  ) {
    return fallback;
  }

  try {
    const parsed = new URL(trimmed, "http://localhost");
    if (
      parsed.origin !== "http://localhost" ||
      !parsed.pathname.startsWith("/")
    ) {
      return fallback;
    }
    return `${parsed.pathname}${parsed.search}${parsed.hash}`;
  } catch {
    return fallback;
  }
}
