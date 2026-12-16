import { NextResponse, type NextRequest } from "next/server";
import { sanitizeNextPath } from "@/lib/auth-session";
import { createClient } from "@/lib/supabase/server";

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const code = searchParams.get("code");
  const oauthError = searchParams.get("error");
  const nextPath = sanitizeNextPath(searchParams.get("next"));

  const forwardedProto = request.headers.get("x-forwarded-proto");
  const forwardedHost = request.headers.get("x-forwarded-host");

  const origin =
    forwardedProto && forwardedHost
      ? `${forwardedProto}://${forwardedHost}`
      : request.nextUrl.origin;

  if (oauthError || !code) {
    return NextResponse.redirect(new URL("/login?error=oauth_failed", origin));
  }

  try {
    const supabase = await createClient();
    const { error } = await supabase.auth.exchangeCodeForSession(code);

    if (error) {
      return NextResponse.redirect(
        new URL("/login?error=oauth_failed", origin),
      );
    }

    return NextResponse.redirect(new URL(nextPath, origin));
  } catch {
    return NextResponse.redirect(new URL("/login?error=oauth_failed", origin));
  }
}
