#!/usr/bin/env node
/**
 * Opt-in LIVE smoke test (not part of `npm test`): calls each real external
 * provider once from this computer and prints what happened.
 *
 *   cd backend
 *   npm run smoke-providers
 *
 * Use it when weather or shop search "does not work": the reason column says
 * whether it is a timeout, no internet (network/dns), a proxy problem or the
 * provider refusing the request (http_403 = usually PROVIDER_USER_AGENT not set,
 * http_429/504 = server busy).
 */
import { checkProviders } from "../services/providerHealth.js";

const out = await checkProviders();
for (const r of out.results) {
  const status = r.ok ? "OK  " : "FAIL";
  console.log(`${status}  ${r.name.padEnd(34)} ${String(r.latency_ms).padStart(6)} ms  ${r.ok ? r.detail || "" : `${r.reason} ${r.detail || ""}`}`);
}
for (const w of out.warnings) console.log(`WARN  ${w}`);
process.exit(out.all_ok ? 0 : 1);
