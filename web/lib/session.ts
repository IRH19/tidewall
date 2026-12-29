import { createHash } from "node:crypto";
import { EncryptJWT, jwtDecrypt } from "jose";
import * as client from "openid-client";
import { oidc } from "./oidc";

export type Session = {
  accessToken: string;
  refreshToken: string;
  /** Seconds since 1970 */
  expiresAt: number;
  name: string;
};

export const SESSION_COOKIE = "session";
export const LOGIN_COOKIE = "login";
/** Matches the longest Keycloak session, 8 hours. */
export const SESSION_SECONDS = 28_800;

export const cookieOptions = (maxAge: number) =>
  ({ httpOnly: true, secure: true, sameSite: "lax", path: "/", maxAge }) as const;

const key = () => createHash("sha256").update(process.env.SESSION_SECRET!).digest();

/** Encrypts a cookie value. The purpose stops one kind of cookie being used as another. */
export const seal = (purpose: string, value: object, seconds: number) =>
  new EncryptJWT({ value })
    .setProtectedHeader({ alg: "dir", enc: "A256GCM" })
    .setAudience(purpose)
    .setExpirationTime(`${seconds}s`)
    .encrypt(key());

export async function unseal<T>(purpose: string, sealed: string | undefined): Promise<T | null> {
  if (!sealed) return null;
  try {
    const { payload } = await jwtDecrypt<{ value: T }>(sealed, key(), { audience: purpose });
    return payload.value;
  } catch {
    return null;
  }
}

type Tokens = client.TokenEndpointResponse & client.TokenEndpointResponseHelpers;

export const toSession = (tokens: Tokens, name: string): Session => ({
  accessToken: tokens.access_token,
  refreshToken: tokens.refresh_token!,
  expiresAt: Math.floor(Date.now() / 1000) + (tokens.expiresIn() ?? 0),
  name,
});

/** Returns the session unchanged while it is fresh, a new one after a refresh, or null. */
export async function refreshed(session: Session): Promise<Session | null> {
  if (session.expiresAt - Date.now() / 1000 > 30) return session;
  try {
    return toSession(await client.refreshTokenGrant(oidc(), session.refreshToken), session.name);
  } catch (error) {
    // Keycloak said no: sign in again. Anything else is an outage, so keep the session.
    if (error instanceof client.ResponseBodyError && error.status < 500) return null;
    return session;
  }
}
