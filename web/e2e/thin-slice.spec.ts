import { execFileSync } from "node:child_process";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

async function signIn(page: Page, user: string) {
  await page.goto("/");
  await expect(page).toHaveURL(/localhost:8080\/realms\/app\//);
  await page.getByLabel("Username or email").fill(user);
  await page.getByRole("textbox", { name: "Password" }).fill(process.env.DEMO_PASSWORD!);
  await page.getByRole("button", { name: "Sign In" }).click();
  await expect(page).toHaveURL("http://localhost:3000/");
}

/** Sends one risky payment through the real simulator. */
function sendPayment(): { decision_id: string; action: string; trace_id: string } {
  const output = execFileSync("just", ["seed"], { cwd: "..", encoding: "utf8" });
  return JSON.parse(output.trim().split("\n").at(-1)!);
}

test("a payment appears live for a signed-in analyst, as one trace", async ({ page }) => {
  await signIn(page, "analyst");
  await expect(page.getByRole("status")).toHaveText("Live");
  // The page loads the newest 50 alerts, so follow the newest row instead of counting rows.
  const row = page.locator("tbody tr").first();
  const before = (await row.count()) ? await row.textContent() : "";

  const payment = sendPayment();
  expect(payment.action).toBe("HOLD");

  await expect(row).not.toHaveText(before!);
  await expect(row).toContainText("Held");
  await expect(row).toContainText("RM");
  await expect(row).toContainText("Remote access was on");

  // The spans arrive in batches, a few seconds after the row.
  await expect(async () => {
    const response = await fetch(`http://localhost:3200/api/traces/${payment.trace_id}`);
    const spans = (await response.json()).batches.flatMap(
      (batch: {
        resource: { attributes: { key: string; value: { stringValue: string } }[] };
        scopeSpans: { spans: { name: string }[] }[];
      }) => {
        const service = batch.resource.attributes.find((a) => a.key === "service.name");
        return batch.scopeSpans.flatMap((s) =>
          s.spans.map((span) => `${service?.value.stringValue}: ${span.name}`),
        );
      },
    );
    expect(spans).toEqual(
      expect.arrayContaining([
        "simulator: simulated payment",
        "scoring-api: POST /v1/payments/score",
        "outbox-relay: publish payments.scored",
        "alert-worker: process payments.scored",
        "history-worker: process payments.scored",
        "scoring-api: alert push",
      ]),
    );
  }).toPass({ timeout: 30_000 });

  const shown = await row.textContent();
  await page.reload();
  await expect(row).toHaveText(shown!);
});

test("an account without the analyst role is refused", async ({ page }) => {
  await signIn(page, "visitor");
  await expect(page.getByRole("heading", { name: "You cannot open alerts" })).toBeVisible();
  expect((await page.request.get("/api/alerts/stream")).status()).toBe(403);
});

test("nothing opens without a session, and signing out ends it", async ({ page, request }) => {
  expect((await request.get("/api/alerts/stream")).status()).toBe(401);

  await signIn(page, "analyst");
  const cookies = await page.context().cookies("http://localhost:3000");
  const session = cookies.find((cookie) => cookie.name === "session")!;
  expect(session).toMatchObject({ httpOnly: true, secure: true, sameSite: "Lax" });
  expect(session.value.length).toBeLessThan(4000);

  const forged = await page.request.post("/auth/logout", {
    headers: { Origin: "http://evil.test" },
  });
  expect(forged.status()).toBe(403);

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "You are signed out" })).toBeVisible();
  await page.goto("/");
  await expect(page.getByLabel("Username or email")).toBeVisible();
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`the alerts page passes axe in the ${colorScheme} theme`, async ({ page }) => {
    await page.emulateMedia({ colorScheme });
    await signIn(page, "analyst");
    await expect(page.getByRole("status")).toHaveText("Live");
    const tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
    const { violations } = await new AxeBuilder({ page }).withTags(tags).analyze();
    expect(violations).toEqual([]);
  });
}
