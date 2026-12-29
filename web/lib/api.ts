import createClient from "openapi-fetch";
import type { components, paths } from "./api-types";

export type Alert = components["schemas"]["Alert"];

export const api = (accessToken: string) =>
  createClient<paths>({
    baseUrl: process.env.API_URL,
    headers: { Authorization: `Bearer ${accessToken}` },
    cache: "no-store",
  });
