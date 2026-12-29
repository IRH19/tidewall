# 0006. The web server holds the session, not the browser

Status: accepted, 2026-12-29

## Context

Analysts sign in through Keycloak. The API checks a Keycloak access token and a role on every route. Something has to hold that token between requests.

## Decision

The Next.js server signs the user in with the authorization code flow and PKCE. It keeps the tokens in one encrypted cookie that scripts cannot read, renews them shortly before they expire, and calls the API for the browser. Services sign in with client credentials. Each Keycloak client can only receive its own role, so a token issued to the web app can never submit a payment.

## Rejected

- **Tokens in the browser.** Any injected script could steal them.
- **Sessions in Valkey.** Another moving part, needed only to end a session at once. An access token lives 5 minutes, which is the delay we accept.
- **Auth.js.** It adds a large layer over the one flow we need. `openid-client` is a certified OpenID Connect library and does the protocol work.

## Consequence

Changes to `config/keycloak/realm.json` reach an existing setup only after `just reset`, because Keycloak imports a realm once.
