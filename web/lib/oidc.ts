import * as client from "openid-client";

const env = (name: string) => {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set`);
  return value;
};

export const appUrl = (path: string) => new URL(path, env("APP_ORIGIN"));

let cached: client.Configuration | undefined;

/** Browsers reach Keycloak at its public address, this server at its internal one. */
export function oidc(): client.Configuration {
  if (cached) return cached;
  const issuer = env("OIDC_ISSUER");
  const internal = `${env("OIDC_INTERNAL_URL")}/protocol/openid-connect`;
  cached = new client.Configuration(
    {
      issuer,
      authorization_endpoint: `${issuer}/protocol/openid-connect/auth`,
      token_endpoint: `${internal}/token`,
      jwks_uri: `${internal}/certs`,
      end_session_endpoint: `${internal}/logout`,
    },
    "web",
    env("OIDC_CLIENT_SECRET"),
  );
  // shortcut: plain HTTP to Keycloak inside the local network, remove before any public host.
  client.allowInsecureRequests(cached);
  return cached;
}
