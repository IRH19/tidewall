import type { NextRequest } from "next/server";
import { SESSION_COOKIE, unseal, type Session } from "@/lib/session";

// A browser stops reconnecting after an error status, so an outage is an empty stream instead.
const tryAgainLater = () =>
  new Response("retry: 5000\n\n", { headers: { "Content-Type": "text/event-stream" } });

/** Passes the live stream through, so the browser never holds an access token. */
export async function GET(request: NextRequest) {
  const session = await unseal<Session>("session", request.cookies.get(SESSION_COOKIE)?.value);
  const headers = new Headers({ Authorization: `Bearer ${session?.accessToken}` });
  const last = request.headers.get("last-event-id");
  if (last) headers.set("Last-Event-ID", last);
  const after = request.nextUrl.searchParams.get("after") ?? "0";
  try {
    const upstream = await fetch(
      `${process.env.API_URL}/v1/alerts/stream?after=${encodeURIComponent(after)}`,
      { headers, signal: request.signal, cache: "no-store" },
    );
    if (upstream.status >= 500) return tryAgainLater();
    return new Response(upstream.body, {
      status: upstream.status,
      headers: {
        "Content-Type": upstream.headers.get("content-type") ?? "text/event-stream",
        "Cache-Control": "no-store",
      },
    });
  } catch {
    return tryAgainLater();
  }
}
