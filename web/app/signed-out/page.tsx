import { Frame } from "../frame";

export default async function SignedOut({
  searchParams,
}: {
  searchParams: Promise<{ failed?: string }>;
}) {
  const { failed } = await searchParams;
  return (
    <Frame>
      <h1>{failed ? "Sign-in did not finish" : "You are signed out"}</h1>
      <div className="message">
        {failed && <p>The sign-in took too long or was interrupted. Nothing was changed.</p>}
        <a href="/auth/login">Sign in</a>
      </div>
    </Frame>
  );
}
