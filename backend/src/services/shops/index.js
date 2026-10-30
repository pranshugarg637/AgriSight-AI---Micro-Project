import { config } from "../../config/index.js";
import { roundCoord, TtlCache } from "../geo.js";
import { OverpassShopProvider } from "./overpass.js";
import { GooglePlacesShopProvider } from "./googlePlaces.js";

export function createShopProvider(name = config.help.shopProvider) {
  if (name === "google") {
    if (!config.help.googlePlacesApiKey) {
      console.warn("[shops] SHOP_PROVIDER=google but GOOGLE_PLACES_API_KEY is empty -- using the free OpenStreetMap search instead.");
    } else {
      return new GooglePlacesShopProvider({ apiKey: config.help.googlePlacesApiKey, timeoutMs: config.help.providerTimeoutMs });
    }
  }
  return new OverpassShopProvider({
    urls: config.help.overpassUrls,
    userAgent: config.help.providerUserAgent,
    timeoutMs: config.help.providerTimeoutMs,
    serverTimeoutS: config.help.overpassServerTimeoutS,
    nameSearch: config.help.shopNameSearch,
  });
}

/** True when PROVIDER_USER_AGENT still has the placeholder contact. */
export function userAgentIsPlaceholder(ua = config.help.providerUserAgent) {
  return /set PROVIDER_USER_AGENT|you@example\.com|example\.com/i.test(String(ua || ""));
}

/**
 * Wraps a provider with: coordinate rounding (~110 m) before anything leaves
 * the server, a progressive radius (5 km -> 15 km -> 30 km by default) until
 * something is found, an in-memory TTL cache keyed on the rounded point (so
 * repeated requests from the same village do not hit the provider), and error
 * isolation (provider outage -> empty list + `provider_error` + reason code,
 * never a crash).
 */
export class ShopFinder {
  constructor(provider, { ttlSeconds = config.help.shopCacheTtlSeconds, radiusM, radii, limit = config.help.shopMaxResults } = {}) {
    this.provider = provider;
    this.cache = new TtlCache(ttlSeconds);
    this.radii = radii && radii.length ? radii : radiusM ? [radiusM] : config.help.shopSearchRadiiM;
    this.radiusM = this.radii[this.radii.length - 1];
    this.limit = limit;
  }

  async find(lat, lng) {
    const rlat = roundCoord(lat);
    const rlng = roundCoord(lng);
    const key = `${this.provider.name}:${rlat},${rlng}`;
    const cached = this.cache.get(key);
    if (cached) return { ...cached, cached: true };
    let shops = [];
    let searchedRadius = this.radii[0];
    try {
      for (const r of this.radii) {
        searchedRadius = r;
        shops = await this.provider.search({ lat: rlat, lng: rlng, radiusM: r, limit: this.limit });
        if (shops.length) break;
      }
      const out = {
        provider: this.provider.name,
        attribution: this.provider.attribution,
        shops,
        searched_radius_m: searchedRadius,
        provider_error: false,
      };
      this.cache.set(key, out);
      return { ...out, cached: false };
    } catch (err) {
      // log without coordinates
      const reason = err.reason || err.code || err.name || "error";
      console.warn(`[shops] provider ${this.provider.name} failed: ${reason}`);
      return {
        provider: this.provider.name,
        attribution: this.provider.attribution,
        shops: [],
        searched_radius_m: searchedRadius,
        provider_error: true,
        reason,
        cached: false,
      };
    }
  }
}
