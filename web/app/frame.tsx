import type { ReactNode } from "react";

export function Frame({ user, children }: { user?: string; children: ReactNode }) {
  return (
    <>
      <header className="bar">
        <span className="product">{process.env.PRODUCT_NAME}</span>
        {user && (
          <>
            <span className="muted">Signed in as {user}</span>
            <form action="/auth/logout" method="post">
              <button>Sign out</button>
            </form>
          </>
        )}
      </header>
      <main>{children}</main>
    </>
  );
}
