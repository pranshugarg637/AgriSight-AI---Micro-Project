import fetch from "node-fetch";
import { config } from "../config/index.js";

/**
 * Shared helper for calls to free external providers (weather, OpenStreetMap
 * Overpass, Nominatim). Adds a timeout, an optional outbound proxy and turns
 * every failure into a short reason code so the UI can say what went wrong:
 *
 *   timeout | dns | network | proxy | http_<status> | bad_response
 *
 * Node's fetch ignores HTTPS_PROXY on its own. Behind a college/office proxy,
 * set OUTBOUND_PROXY_URL (e.g. http://proxy.example:3128) -- the
 * https-proxy-agent package is then loaded on demand.
 */
export class ProviderError extends Error {
  constructor(reason, message, extra = {}) {
    super(message || reason);
    this.code = "PROVIDER_ERROR";
    this.reason = reason;
    Object.assign(this, extra);
  }
}

export function classifyError(err) {
  if (err instanceof ProviderError) return err.reason;
  if (err?.name === "AbortError" || err?.type === "aborted") return "timeout";
  const code = err?.code || err?.cause?.code || err?.errno;
  if (code === "ENOTFOUND" || code === "EAI_AGAIN") return "dns";
  if (/proxy/i.test(String(err?.message || "")) || code === "ERR_PROXY") return "proxy";
  if (["ECONNREFUSED", "ECONNRESET", "ETIMEDOUT", "EHOSTUNREACH", "ENETUNREACH", "EPIPE", "UND_ERR_SOCKET"].includes(code)) return "network";
  if (err instanceof SyntaxError) return "bad_response";
  return "network";
}

let proxyAgentPromise = null;
async function proxyAgent() {
  const url = config.outbound?.proxyUrl;
  if (!url) return undefined;
  if (!proxyAgentPromise) {
    proxyAgentPromise = import("https-proxy-agent")
      .then((m) => new m.HttpsProxyAgent(url))
      .catch(() => {
        console.warn("[outbound] OUTBOUND_PROXY_URL is set but https-proxy-agent is not installed (npm install https-proxy-agent).");
        return undefined;
      });
  }
  return proxyAgentPromise;
}

/**
 * fetch() + timeout + optional proxy. Resolves to the Response for 2xx/3xx,
 * throws ProviderError(reason) otherwise. `expect` = "json" | "text" | "response".
 */
export async function outboundFetch(url, { timeoutMs = 15000, fetchImpl = fetch, expect = "json", ...options } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const started = Date.now();
  try {
    const agent = fetchImpl === fetch ? await proxyAgent() : undefined;
    const res = await fetchImpl(url, { ...options, signal: controller.signal, ...(agent ? { agent } : {}) });
    if (res.status === 407) throw new ProviderError("proxy", "proxy authentication required", { status: 407 });
    if (!res.ok) throw new ProviderError(`http_${res.status}`, `provider responded ${res.status}`, { status: res.status });
    if (expect === "response") return res;
    try {
      return expect === "text" ? await res.text() : await res.json();
    } catch {
      throw new ProviderError("bad_response", "provider sent an unreadable response");
    }
  } catch (err) {
    if (err instanceof ProviderError) throw err;
    throw new ProviderError(classifyError(err), err?.message);
  } finally {
    clearTimeout(timer);
    if (options.onLatency) options.onLatency(Date.now() - started);
  }
}
