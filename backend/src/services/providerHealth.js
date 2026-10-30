import { config } from "../config/index.js";
import { OpenMeteoProvider, MetNorwayProvider } from "./weather.js";
import { OverpassShopProvider } from "./shops/overpass.js";
import { NominatimGeocoder } from "./geocoder.js";
import { mlFetch } from "./mlClient.js";
import { userAgentIsPlaceholder } from "./shops/index.js";
import { classifyError } from "./outbound.js";

/**
 * Live reachability of every external dependency, for the admin monitor
 * (GET /api/health/providers). Each check returns
 *   { name, kind, ok, latency_ms, reason, detail }
 * with the same reason codes as outbound.js (timeout, dns, network, proxy,
 * http_<status>, bad_response). Probes use a fixed public test point (New
 * Delhi) -- never a user's location.
 */
const TEST_POINT = { lat: 28.61, lng: 77.21 };

async function timed(name, kind, fn) {
  const t0 = Date.now();
  try {
    const detail = await fn();
    return { name, kind, ok: true, latency_ms: Date.now() - t0, reason: null, detail: detail || null };
  } catch (err) {
    return { name, kind, ok: false, latency_ms: Date.now() - t0, reason: err?.reason || classifyError(err), detail: String(err?.message || "").slice(0, 200) };
  }
}

export function defaultChecks() {
  const checks = [];
  for (const p of config.weather.providers) {
    if (p === "open-meteo") {
      const prov = new OpenMeteoProvider({ timeoutMs: 10000 });
      checks.push(() => timed("open-meteo", "weather", async () => `${(await prov.forecast(TEST_POINT.lat, TEST_POINT.lng, 1)).hourly.length} hours`));
    } else if (p === "met-norway") {
      const prov = new MetNorwayProvider({ timeoutMs: 10000 });
      checks.push(() => timed("met-norway", "weather", async () => `${(await prov.forecast(TEST_POINT.lat, TEST_POINT.lng, 1)).hourly.length} hours`));
    }
  }
  const overpass = new OverpassShopProvider({ urls: config.help.overpassUrls, userAgent: config.help.providerUserAgent });
  for (const url of config.help.overpassUrls) {
    checks.push(() => timed(`overpass: ${new URL(url).host}`, "shops", async () => (await overpass.ping(url), "reachable")));
  }
  const geocoder = new NominatimGeocoder({ timeoutMs: 10000 });
  checks.push(() => timed("nominatim", "geocoding", async () => `${(await geocoder.search("New Delhi")).length} result(s)`));
  checks.push(() =>
    timed("ml-service", "internal", async () => {
      const res = await mlFetch("/api/health", { timeoutMs: 10000 });
      const h = await res.json();
      if (!res.ok) throw Object.assign(new Error(h?.detail || "ml error"), { reason: `http_${res.status}` });
      if (!h.model_loaded) throw Object.assign(new Error("model not loaded"), { reason: "model_not_loaded" });
      return `model loaded, knowledge base ${h.knowledge_base_ready ? "ready" : "empty"}`;
    })
  );
  checks.push(() =>
    timed("ollama", "internal", async () => {
      const res = await mlFetch("/api/health", { timeoutMs: 10000 });
      const h = await res.json();
      if (!h.llm_reachable) throw Object.assign(new Error("Ollama is not reachable from the ML service (run: ollama serve)"), { reason: "unreachable" });
      return "reachable";
    })
  );
  return checks;
}

export async function checkProviders(checks = defaultChecks()) {
  const results = await Promise.all(checks.map((c) => c()));
  const warnings = [];
  if (userAgentIsPlaceholder()) {
    warnings.push("PROVIDER_USER_AGENT still has the placeholder contact. Set your real email in .env -- MET Norway and Nominatim may block requests without it.");
  }
  return { checked_at: new Date().toISOString(), all_ok: results.every((r) => r.ok), results, warnings };
}
