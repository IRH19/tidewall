import { NextResponse, type NextRequest } from "next/server";
import * as client from "openid-client";
import { appUrl, oidc } from "@/lib/oidc";
import {
  cookieOptions,
  LOGIN_COOKIE,
  seal,
  SESSION_COOKIE,
  SESSION_SECONDS,
  toSession,
  unseal,
} from "@/lib/session";

export async function GET(request: NextRequest) {
  const login = await unseal<{ verifier: string; state: string }>(
    "login",
    request.cookies.get(LOGIN_COOKIE)?.value,
  );
  let response: NextResponse;
  try {
    if (!login) throw new Error("the sign-in took too long or was opened in another browser");
    const tokens = await client.authorizationCodeGrant(
      oidc(),
      appUrl(`/auth/callback${request.nextUrl.search}`),
      { pkceCodeVerifier: login.verifier, expectedState: login.state, idTokenExpected: true },
    );
    const name = String(tokens.claims()?.name ?? "Unknown user");
    const session = await seal("session", toSession(tokens, name), SESSION_SECONDS);
    response = NextResponse.redirect(appUrl("/"));
    response.cookies.set(SESSION_COOKIE, session, cookieOptions(SESSION_SECONDS));
  } catch (error) {
    console.error("sign-in failed:", error instanceof Error ? error.message : "unknown");
    response = NextResponse.redirect(appUrl("/signed-out?failed=1"));
  }
  response.cookies.delete(LOGIN_COOKIE);
  return response;
}
