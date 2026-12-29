/** Formats minor units without going through a float. */
export function formatAmount(minor: number, currency: string): string {
  const digits = String(minor).padStart(3, "0");
  const decimal = `${digits.slice(0, -2)}.${digits.slice(-2)}` as `${number}`;
  return new Intl.NumberFormat("en-MY", { style: "currency", currency }).format(decimal);
}

const time = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Kuala_Lumpur",
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

export const formatTime = (iso: string): string => time.format(new Date(iso));
