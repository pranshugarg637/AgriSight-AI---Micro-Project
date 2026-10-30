import fetch from "node-fetch";
import { haversineMeters, osmMapUrl } from "../geo.js";
import { outboundFetch, ProviderError } from "../outbound.js";

/**
 * OpenStreetMap Overpass provider (free, no API key).
 *
 * Why the search is wider than shop=agrarian: in India most agri-input shops
 * on OpenStreetMap are tagged as a generic shop (or not with a shop tag at
 * all) and only their NAME says what they sell -- "Kisan Seeds & Fertilizers",
 * "कृषि सेवा केंद्र", "Khad Beej Bhandar". So besides the agrarian /
 * garden-centre tags we match names, case-insensitively, in English and Hindi.
 *
 * Failover: the public Overpass servers are often busy (HTTP 429/504). The
 * provider tries each configured server in turn (OVERPASS_URLS) with a short
 * back-off. Respect each server's usage policy: results are cached by the
 * caller and requests carry a descriptive User-Agent; the UI shows
 * "© OpenStreetMap contributors" (ODbL).
 */
export const AGRI_NAME_TERMS = [
  "krishi",
  "kisan",
  "kissan",
  "khad",
  "beej",
  "seed",
  "seeds",
  "agro",
  "agri",
  "fertili[sz]er",
  "pesticide",
  "agrochem",
  "beej bhandar",
  "कृषि",
  "किसान",
  "खाद",
  "बीज",
];

const TAG_FILTERS = [
  ['"shop"="agrarian"', "agri_input"],
  ['"shop"="garden_centre"', "garden_centre"],
  ['"shop"="farm"', "agri_input"],
];

/** Classify a found element: what kind of help it is. */
export function shopKind(tags = {}) {
  if (tags.shop === "agrarian" || tags.shop === "farm") return "agri_input";
  if (tags.shop === "garden_centre") return "garden_centre";
  return "agri_input";
}

export class OverpassShopProvider {
  constructor({ url, urls, userAgent, timeoutMs = 30000, serverTimeoutS = 25, nameSearch = true, retryDelayMs = 400, fetchImpl = fetch }) {
    this.name = "overpass";
    this.attribution = "© OpenStreetMap contributors (ODbL) — data via Overpass API";
    this.urls = (urls && urls.length ? urls : [url]).filter(Boolean);
    this.url = this.urls[0];
    this.userAgent = userAgent;
    this.timeoutMs = timeoutMs;
    this.serverTimeoutS = serverTimeoutS;
    this.nameSearch = nameSearch;
    this.retryDelayMs = retryDelayMs;
    this.fetch = fetchImpl;
    this.lastErrors = [];
  }

  buildQuery(lat, lng, radiusM) {
    const around = `(around:${Math.round(radiusM)},${lat},${lng})`;
    const parts = [];
    for (const [filter] of TAG_FILTERS) {
      parts.push(`node[${filter}]${around};`, `way[${filter}]${around};`);
    }
    if (this.nameSearch) {
      const re = AGRI_NAME_TERMS.join("|");
      // Named places of any shop/craft/office kind whose name looks agricultural.
      parts.push(`node["name"~"${re}",i]["shop"]${around};`, `way["name"~"${re}",i]["shop"]${around};`);
      parts.push(`node["name"~"${re}",i]["office"]${around};`, `node["name"~"${re}",i]["amenity"]${around};`);
    }
    return `[out:json][timeout:${this.serverTimeoutS}];(\n${parts.join("")}\n);out center tags 80;`;
  }

  async query(body) {
    this.lastErrors = [];
    for (let i = 0; i < this.urls.length; i++) {
      const url = this.urls[i];
      try {
        return await outboundFetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/x-www-form-urlencoded", "User-Agent": this.userAgent },
          body,
          timeoutMs: this.timeoutMs,
          fetchImpl: this.fetch,
        });
      } catch (err) {
        this.lastErrors.push({ url, reason: err.reason || "network" });
        if (i < this.urls.length - 1 && this.retryDelayMs) await new Promise((r) => setTimeout(r, this.retryDelayMs * (i + 1)));
      }
    }
    const reasons = this.lastErrors.map((e) => e.reason).join(",");
    throw new ProviderError(this.lastErrors[0]?.reason || "network", `all Overpass servers failed (${reasons})`, { tried: this.lastErrors });
  }

  async search({ lat, lng, radiusM, limit }) {
    const body = new URLSearchParams({ data: this.buildQuery(lat, lng, radiusM) }).toString();
    const data = await this.query(body);
    const seen = new Set();
    return (data.elements || [])
      .map((el) => {
        const t = el.tags || {};
        const plat = el.lat ?? el.center?.lat;
        const plng = el.lon ?? el.center?.lon;
        if (!Number.isFinite(plat) || !Number.isFinite(plng)) return null;
        const id = `osm:${el.type}/${el.id}`;
        if (seen.has(id)) return null;
        seen.add(id);
        const address = [t["addr:housenumber"], t["addr:street"], t["addr:place"] || t["addr:village"], t["addr:city"] || t["addr:district"]]
          .filter(Boolean)
          .join(", ");
        return {
          id,
          name: t.name || t["name:en"] || t["name:hi"] || null,
          kind: shopKind(t),
          lat: plat,
          lng: plng,
          phone: t.phone || t["contact:phone"] || t.mobile || t["contact:mobile"] || null,
          address: address || null,
          opening_hours: t.opening_hours || null,
          distance_m: Math.round(haversineMeters(lat, lng, plat, plng)),
          map_url: osmMapUrl(plat, plng),
          source: "openstreetmap",
        };
      })
      .filter(Boolean)
      .sort((a, b) => a.distance_m - b.distance_m)
      .slice(0, limit);
  }

  /** Lightweight reachability probe for /api/health/providers (one server). */
  async ping(url = this.urls[0]) {
    const body = new URLSearchParams({ data: "[out:json][timeout:5];node(1);out ids;" }).toString();
    return outboundFetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded", "User-Agent": this.userAgent },
      body,
      timeoutMs: 10000,
      fetchImpl: this.fetch,
    });
  }
}
