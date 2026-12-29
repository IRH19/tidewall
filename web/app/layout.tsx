import type { ReactNode } from "react";
import "./globals.css";

// The security policy needs a new nonce for every page, so nothing is built ahead of time.
export const dynamic = "force-dynamic";

export const generateMetadata = () => ({
  title: `Alerts - ${process.env.PRODUCT_NAME}`,
});

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
