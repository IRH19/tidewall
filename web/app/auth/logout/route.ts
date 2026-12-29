import { NextResponse, type NextRequest } from "next/server";
import { appUrl, oidc } from "@/lib/oidc";
import { SESSION_COOKIE, unseal, type Session } from "@/lib/session";

export async function POST(request: NextRequest) {
  if (request.headers.get("origin") !== process.env.APP_ORIGIN) {
    return new NextResponse(null, { status: 403 });
  }
  const session = await unseal<Session>("session", request.cookies.get(SESSION_COOKIE)?.value);
  if (session) {
    // Ends the Keycloak session too, so the next person at this computer cannot walk back in.
    await fetch(oidc().serverMetadata().end_session_endpoint!, {
      method: "POST",
      body: new URLSearchParams({
        client_id: "web",
        client_secret: process.env.OIDC_CLIENT_SECRET!,
        refresh_token: session.refreshToken,
      }),
    }).catch(() => console.error("Keycloak did not confirm the sign-out"));
  }
  const response = NextResponse.redirect(appUrl("/signed-out"), 303);
  response.cookies.delete(SESSION_COOKIE);
  return response;
}
