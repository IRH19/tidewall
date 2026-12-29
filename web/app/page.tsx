import { cookies } from "next/headers";
import { api } from "@/lib/api";
import { SESSION_COOKIE, unseal, type Session } from "@/lib/session";
import { AlertTable, LiveAlerts } from "./alerts";
import { Frame } from "./frame";

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ before?: string }>;
}) {
  const session = await unseal<Session>("session", (await cookies()).get(SESSION_COOKIE)?.value);
  if (!session) return null; // proxy.ts already sent this visitor to sign in
  const before = Number((await searchParams).before) || undefined;

  const { data, response } = await api(session.accessToken)
    .GET("/v1/alerts", { params: { query: { before } } })
    .catch(() => ({ data: undefined, response: undefined }));

  if (response?.status === 403) {
    return (
      <Frame user={session.name}>
        <h1>You cannot open alerts</h1>
        <div className="message">
          <p>
            Your account does not have the analyst role. Ask your administrator to add it, then sign
            in again.
          </p>
        </div>
      </Frame>
    );
  }
  if (!data) {
    return (
      <Frame user={session.name}>
        <h1>Alerts could not be loaded</h1>
        <div className="message">
          <p>The scoring service did not answer. Payments that were already held stay held.</p>
          <a href="/">Try again</a>
        </div>
      </Frame>
    );
  }
  const older = data.next_cursor && <a href={`/?before=${data.next_cursor}`}>Older alerts</a>;
  return (
    <Frame user={session.name}>
      {before ? (
        <>
          <div className="heading">
            <h1>Older alerts</h1>
            <a href="/">Back to the newest</a>
          </div>
          <AlertTable alerts={data.items} />
        </>
      ) : (
        <LiveAlerts initial={data.items} />
      )}
      <div className="message">{older}</div>
    </Frame>
  );
}
