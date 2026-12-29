import { NextResponse } from "next/server";
import * as client from "openid-client";
import { appUrl, oidc } from "@/lib/oidc";
import { cookieOptions, LOGIN_COOKIE, seal } from "@/lib/session";

export async function GET() {
  const verifier = client.randomPKCECodeVerifier();
  const state = client.randomState();
  const target = client.buildAuthorizationUrl(oidc(), {
    redirect_uri: appUrl("/auth/callback").href,
    scope: "openid",
    state,
    code_challenge: await client.calculatePKCECodeChallenge(verifier),
    code_challenge_method: "S256",
  });
  const response = NextResponse.redirect(target);
  const sealed = await seal("login", { verifier, state }, 600);
  response.cookies.set(LOGIN_COOKIE, sealed, cookieOptions(600));
  response.headers.set("Cache-Control", "no-store");
  return response;
}
