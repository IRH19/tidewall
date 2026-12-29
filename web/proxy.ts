import { NextResponse, type NextRequest } from "next/server";
import {
  cookieOptions,
  refreshed,
  seal,
  SESSION_COOKIE,
  SESSION_SECONDS,
  unseal,
  type Session,
} from "@/lib/session";

/** Every page and API route passes here: no session, no entry. */
export async function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const nonce = crypto.randomUUID();
  const csp = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${process.env.NODE_ENV === "development" ? " 'unsafe-eval'" : ""}`,
    `style-src 'self' 'nonce-${nonce}'`,
    "img-src 'self'",
    "font-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
  const headers = new Headers(request.headers);
  headers.set("Content-Security-Policy", csp);

  let renewed: string | undefined;
  if (pathname !== "/signed-out" && !pathname.startsWith("/auth/")) {
    const before = await unseal<Session>("session", request.cookies.get(SESSION_COOKIE)?.value);
    const session = before && (await refreshed(before));
    if (!session) {
      return pathname.startsWith("/api/")
        ? new NextResponse(null, { status: 401 })
        : NextResponse.redirect(new URL("/auth/login", process.env.APP_ORIGIN));
    }
    if (session !== before) {
      renewed = await seal("session", session, SESSION_SECONDS);
      request.cookies.set(SESSION_COOKIE, renewed);
      headers.set("cookie", request.cookies.toString());
    }
  }

  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", csp);
  if (renewed) response.cookies.set(SESSION_COOKIE, renewed, cookieOptions(SESSION_SECONDS));
  return response;
}

export const config = { matcher: "/((?!_next/static|_next/image|icon.svg).*)" };
