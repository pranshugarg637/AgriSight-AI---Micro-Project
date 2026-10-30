import fetch from "node-fetch";
import { config } from "../config/index.js";
import { roundCoord, TtlCache } from "./geo.js";
import { outboundFetch, classifyError } from "./outbound.js";

/**
 * Hourly forecast behind a small interface: forecast(lat, lng) ->
 * { available, source, hourly:[{time, temperature_c, relative_humidity, precipitation_mm}] }.
 *
 * Providers (both free, no API key):
 *  - Open-Meteo (primary): free for non-commercial use, data CC BY 4.0,
 *    "Weather data by Open-Meteo.com" must be shown.
 *  - MET Norway Locationforecast 2.0 (automatic fallback): free, no key, but
 *    the terms require an identifying User-Agent with contact details
 *    (PROVIDER_USER_AGENT) and the credit "Data from MET Norway".
 *
 * Outages never throw to the caller: the service returns available:false with
 * a reason code, or the last good forecast marked stale:true.
 */
export class OpenMeteoProvider {
  constructor({ url = config.weather.openMeteoUrl, timeoutMs = config.weather.timeoutMs, fetchImpl = fetch } = {}) {
    this.name = "open-meteo";
    this.attribution = "Weather data by Open-Meteo.com (CC BY 4.0)";
    this.url = url;
    this.timeoutMs = timeoutMs;
    this.fetch = fetchImpl;
  }

  async forecast(lat, lng, days = 7) {
    const params = new URLSearchParams({
      latitude: String(lat),
      longitude: String(lng),
      hourly: "temperature_2m,relative_humidity_2m,precipitation",
      forecast_days: String(days),
      timezone: "auto",
    });
    const data = await outboundFetch(`${this.url}?${params}`, { timeoutMs: this.timeoutMs, fetchImpl: this.fetch });
    const h = data.hourly || {};
    const hourly = (h.time || []).map((time, i) => ({
      time,
      temperature_c: h.temperature_2m?.[i] ?? null,
      relative_humidity: h.relative_humidity_2m?.[i] ?? null,
      precipitation_mm: h.precipitation?.[i] ?? null,
    }));
    if (!hourly.length) throw Object.assign(new Error("empty forecast"), { reason: "bad_response" });
    return { available: true, source: this.name, attribution: this.attribution, timezone: data.timezone || null, hourly };
  }
}

/**
 * Local clock offset in minutes for grouping MET Norway's UTC hours into days.
 * India uses one time zone (IST, UTC+05:30) everywhere, so points inside
 * India's bounding box get +330; elsewhere we approximate from longitude.
 */
export function approxUtcOffsetMinutes(lng, lat = null) {
  if (lat != null && lat >= 6 && lat <= 37.5 && lng >= 68 && lng <= 97.5) return 330;
  return Math.round((lng / 15) * 2) * 30;
}

function toLocalIso(utcIso, offsetMinutes) {
  const t = new Date(new Date(utcIso).getTime() + offsetMinutes * 60000);
  return t.toISOString().slice(0, 16); // "YYYY-MM-DDTHH:MM", same shape as Open-Meteo
}

export class MetNorwayProvider {
  constructor({
    url = config.weather.metNorwayUrl,
    userAgent = config.help.providerUserAgent,
    timeoutMs = config.weather.timeoutMs,
    fetchImpl = fetch,
  } = {}) {
    this.name = "met-norway";
    this.attribution = "Data from MET Norway (api.met.no, CC BY 4.0)";
    this.url = url;
    this.userAgent = userAgent;
    this.timeoutMs = timeoutMs;
    this.fetch = fetchImpl;
  }

  async forecast(lat, lng, days = 7) {
    // The API requires at most 4 decimals (we already round to 2).
    const params = new URLSearchParams({ lat: String(roundCoord(lat, 4)), lon: String(roundCoord(lng, 4)) });
    const data = await outboundFetch(`${this.url}?${params}`, {
      timeoutMs: this.timeoutMs,
      fetchImpl: this.fetch,
      headers: { "User-Agent": this.userAgent, Accept: "application/json" },
    });
    // MET gives UTC times; we shift them to an approximate local clock so the
    // per-day grouping matches the farmer's day (IST for India).
    const offset = approxUtcOffsetMinutes(lng, lat);
    const until = Date.now() + days * 86400000;
    const hourly = (data?.properties?.timeseries || [])
      .filter((ts) => ts?.data?.next_1_hours && new Date(ts.time).getTime() <= until)
      .map((ts) => ({
        time: toLocalIso(ts.time, offset),
        temperature_c: ts.data?.instant?.details?.air_temperature ?? null,
        relative_humidity: ts.data?.instant?.details?.relative_humidity ?? null,
        precipitation_mm: ts.data?.next_1_hours?.details?.precipitation_amount ?? null,
      }));
    if (!hourly.length) throw Object.assign(new Error("empty forecast"), { reason: "bad_response" });
    return {
      available: true,
      source: this.name,
      attribution: this.attribution,
      timezone: `UTC${offset >= 0 ? "+" : "-"}${String(Math.floor(Math.abs(offset) / 60)).padStart(2, "0")}:${String(Math.abs(offset) % 60).padStart(2, "0")} (approx.)`,
      hourly,
    };
  }
}

/** Per-day summary for simple display: min/max temperature, mean humidity, total rain. */
export function summarizeDaily(hourly = []) {
  const byDay = new Map();
  for (const h of hourly) {
    const date = String(h.time).slice(0, 10);
    if (!byDay.has(date)) byDay.set(date, { date, temps: [], rh: [], rain: 0, rainKnown: false });
    const d = byDay.get(date);
    if (Number.isFinite(h.temperature_c)) d.temps.push(h.temperature_c);
    if (Number.isFinite(h.relative_humidity)) d.rh.push(h.relative_humidity);
    if (Number.isFinite(h.precipitation_mm)) {
      d.rain += h.precipitation_mm;
      d.rainKnown = true;
    }
  }
  const r1 = (v) => Math.round(v * 10) / 10;
  return [...byDay.values()].map((d) => ({
    date: d.date,
    temp_min_c: d.temps.length ? r1(Math.min(...d.temps)) : null,
    temp_max_c: d.temps.length ? r1(Math.max(...d.temps)) : null,
    humidity_mean_pct: d.rh.length ? Math.round(d.rh.reduce((a, b) => a + b, 0) / d.rh.length) : null,
    rain_mm: d.rainKnown ? r1(d.rain) : null,
    hours: d.temps.length,
  }));
}

export function createWeatherProviders(names = config.weather.providers) {
  const out = [];
  for (const n of names) {
    if (n === "open-meteo") out.push(new OpenMeteoProvider());
    else if (n === "met-norway") out.push(new MetNorwayProvider());
  }
  return out.length ? out : [new OpenMeteoProvider()];
}

export class WeatherService {
  /**
   * @param {object|object[]} providers  one provider or an ordered list (first = primary)
   */
  constructor(providers = createWeatherProviders(), ttlSeconds = config.weather.cacheTtlSeconds, { staleMaxSeconds = config.weather.staleMaxSeconds, now = () => Date.now() } = {}) {
    this.providers = Array.isArray(providers) ? providers : [providers];
    this.provider = this.providers[0];
    this.cache = new TtlCache(ttlSeconds);
    this.lastGood = new TtlCache(staleMaxSeconds, 500);
    this.now = now;
  }

  async forecast(lat, lng, days = 7) {
    const rlat = roundCoord(lat, 2);
    const rlng = roundCoord(lng, 2);
    const key = `${rlat},${rlng},${days}`;
    const hit = this.cache.get(key);
    if (hit) return { ...hit, cached: true };
    const tried = [];
    for (const provider of this.providers) {
      try {
        const out = await provider.forecast(rlat, rlng, days);
        const full = { ...out, fetched_at: new Date(this.now()).toISOString(), stale: false, tried };
        this.cache.set(key, full);
        this.lastGood.set(key, full);
        return { ...full, cached: false };
      } catch (err) {
        const reason = err?.reason || classifyError(err);
        tried.push({ provider: provider.name, reason });
        console.warn(`[weather] provider ${provider.name} failed: ${reason}`);
      }
    }
    const stale = this.lastGood.get(key);
    if (stale) return { ...stale, stale: true, cached: true, tried, reason: tried[0]?.reason || "unavailable" };
    return {
      available: false,
      source: this.provider?.name,
      reason: tried[0]?.reason || "weather_unavailable",
      tried,
      hourly: [],
    };
  }
}
