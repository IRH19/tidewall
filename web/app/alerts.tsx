"use client";

import { Ban, Hand, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import type { Alert } from "@/lib/api";
import { formatAmount, formatTime } from "@/lib/format";

const DECISIONS = {
  BLOCK: { label: "Blocked", Icon: Ban },
  HOLD: { label: "Held", Icon: Hand },
  WARN: { label: "Warned", Icon: TriangleAlert },
  ALLOW: { label: "Allowed", Icon: null },
} satisfies Record<Alert["action"], unknown>;

const REASONS: Record<Alert["reasons"][number], string> = {
  REMOTE_ACCESS: "Remote access was on",
  ACTIVE_CALL: "Customer was on a call",
  FIRST_PAYMENT_TO_PAYEE: "First payment to this account",
  LARGE_AMOUNT: "Large amount",
  MOST_OF_BALANCE: "Takes at least half of the balance",
  UNUSUAL_AMOUNT: "Much more than this customer usually sends",
  NAME_MISMATCH: "Name does not match the account",
  LIMIT_RAISED: "Transfer limit was raised recently",
  PASTED_ACCOUNT: "Account number was pasted",
  NEW_ACCOUNT: "Receiving account is new",
  MONEY_MOVES_ON: "Money leaves the receiving account quickly",
  NEW_DEVICE: "Sent from a new device",
  LONG_ON_SCREEN: "Customer stayed on the payment screen for long",
  UNUSUAL_HOUR: "Unusual time of day for this customer",
  MANY_PAYMENTS: "Several payments within an hour",
  COMBINED_SIGNS: "Several weak signs together",
  RISKY_RECEIVER: "Receiving account looks like a mule",
  CONFIRMED_MULE: "Receiving account is a confirmed mule",
};

export function AlertTable({ alerts, arrivedAfter }: { alerts: Alert[]; arrivedAfter?: number }) {
  return (
    <table>
      <thead>
        <tr>
          <th scope="col">Opened</th>
          <th scope="col">Decision</th>
          <th scope="col" className="amount">
            Amount
          </th>
          <th scope="col">From and to</th>
          <th scope="col">Why</th>
        </tr>
      </thead>
      <tbody>
        {alerts.map((alert) => {
          const { label, Icon } = DECISIONS[alert.action];
          const isNew = arrivedAfter !== undefined && alert.seq > arrivedAfter;
          return (
            <tr key={alert.seq} className={`${alert.action} ${isNew ? "arrived" : ""}`}>
              <td>
                <time dateTime={alert.opened_at}>{formatTime(alert.opened_at)}</time>
              </td>
              <td>
                <span className="decision">
                  {Icon && <Icon size={18} strokeWidth={2} aria-hidden />}
                  {label}
                </span>
              </td>
              <td className="amount">{formatAmount(alert.amount_minor, alert.currency)}</td>
              <td>
                <span className="path">
                  <span>
                    <span className="hidden-text">Account ending </span>
                    {alert.sender_last4}
                  </span>
                  <span className="leg" aria-hidden />
                  <span className="gate" aria-hidden />
                  <span className="leg" aria-hidden />
                  <span>
                    <span className="hidden-text"> to account ending </span>
                    {alert.receiver_last4}
                  </span>
                </span>
              </td>
              <td>
                {alert.reasons.map((reason) => `${REASONS[reason]}.`).join(" ")}
                {alert.degraded && (
                  <span className="muted">
                    {" "}
                    Decided by rules only. Account history or the scam model was unavailable.
                  </span>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

type Connection = "connecting" | "live" | "reconnecting" | "ended";

const CONNECTION = {
  connecting: { label: "Connecting to live updates", style: "muted" },
  live: { label: "Live", style: "live" },
  reconnecting: {
    label: "Not live, reconnecting. New alerts are not shown yet",
    style: "interrupted",
  },
  ended: { label: "Not live. Your session ended", style: "interrupted" },
} satisfies Record<Connection, unknown>;

export function LiveAlerts({ initial }: { initial: Alert[] }) {
  const [alerts, setAlerts] = useState(initial);
  const [connection, setConnection] = useState<Connection>("connecting");
  const newest = initial[0]?.seq ?? 0;

  useEffect(() => {
    const source = new EventSource(`/api/alerts/stream?after=${newest}`);
    let interrupted: ReturnType<typeof setTimeout> | undefined;
    source.addEventListener("ready", () => {
      clearTimeout(interrupted);
      interrupted = undefined;
      setConnection("live");
    });
    source.onmessage = (event) => {
      const alert: Alert = JSON.parse(event.data);
      // shortcut: rows are never dropped, until Phase 6 adds a virtualised list.
      setAlerts((shown) => (shown.some((a) => a.seq === alert.seq) ? shown : [alert, ...shown]));
    };
    // The browser reconnects by itself, except after a refusal, which closes the source.
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) {
        clearTimeout(interrupted);
        setConnection("ended");
      } else {
        // The stream restarts whenever the access token is renewed, which is not worth a warning.
        interrupted ??= setTimeout(() => setConnection("reconnecting"), 3000);
      }
    };
    return () => {
      clearTimeout(interrupted);
      source.close();
    };
  }, [newest]);

  const latest = alerts[0];
  const arrived = latest && latest.seq > newest;
  return (
    <>
      <div className="heading">
        <h1>Alerts</h1>
        <span className={CONNECTION[connection].style} role="status">
          {CONNECTION[connection].style === "interrupted" && (
            <TriangleAlert size={18} strokeWidth={2} aria-hidden />
          )}
          {CONNECTION[connection].label}
        </span>
        {connection === "ended" && <a href="/">Sign in again</a>}
      </div>
      <p className="hidden-text" aria-live="polite">
        {arrived &&
          `New alert: ${DECISIONS[latest.action].label}, ${formatAmount(latest.amount_minor, latest.currency)}`}
      </p>
      {alerts.length > 0 ? (
        <AlertTable alerts={alerts} arrivedAfter={newest} />
      ) : (
        <div className="message">
          <p>No alerts yet. Payments that are held or warned appear here as they happen.</p>
          <p>
            To see one, run <code>just seed</code> in the project folder.
          </p>
        </div>
      )}
    </>
  );
}
