import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import request from "supertest";
import { createApp, isAllowedOrigin } from "../src/app.js";
import { makeDb, makeUser, login } from "./helpers.js";
import { classifyError, outboundFetch, ProviderError } from "../src/services/outbound.js";
import { WeatherService, MetNorwayProvider, OpenMeteoProvider, summarizeDaily, approxUtcOffsetMinutes } from "../src/services/weather.js";
import { OverpassShopProvider, AGRI_NAME_TERMS } from "../src/services/shops/overpass.js";
import { ShopFinder, userAgentIsPlaceholder } from "../src/services/shops/index.js";
import { HelpCenterDirectory } from "../src/services/helpCenters.js";
import { parseCsv, rowsToCenters, mergeIntoDir, stateSlug } from "../src/scripts/importHelpCenters.js";
import { checkProviders } from "../src/services/providerHealth.js";

let db;
before(async () => {
  db = await makeDb();
});
after(async () => db.destroy());

const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body, text: async () => JSON.stringify(body) });
const HOURLY = (n = 48, base = "2026-10-01") =>
  Array.from({ length: n }, (_, i) => ({
    time: `${base.slice(0, 8)}${String(1 + Math.floor(i / 24)).padStart(2, "0")}T${String(i % 24).padStart(2, "0")}:00`,
    temperature_c: 20 + (i % 24) / 2,
    relative_humidity: 80,
    precipitation_mm: i % 24 === 5 ? 2 : 0,
  }));

// ---------------- outbound helper ----------------
test("outbound: failures become reason codes", async () => {
  assert.equal(classifyError(Object.assign(new Error("x"), { name: "AbortError" })), "timeout");
  assert.equal(classifyError(Object.assign(new Error("x"), { code: "ENOTFOUND" })), "dns");
  assert.equal(classifyError(Object.assign(new Error("x"), { code: "ECONNREFUSED" })), "network");
  await assert.rejects(outboundFetch("https://x.test", { fetchImpl: async () => json(429, {}) }), (e) => e instanceof ProviderError && e.reason === "http_429");
  await assert.rejects(outboundFetch("https://x.test", { fetchImpl: async () => json(407, {}) }), (e) => e.reason === "proxy");
  await assert.rejects(
    outboundFetch("https://x.test", { fetchImpl: async () => ({ ok: true, status: 200, json: async () => JSON.parse("{bad") }) }),
    (e) => e.reason === "bad_response"
  );
  assert.deepEqual(await outboundFetch("https://x.test", { fetchImpl: async () => json(200, { a: 1 }) }), { a: 1 });
});

// ---------------- weather ----------------
test("weather: Open-Meteo parsing and daily summary (min/max temp, mean humidity, total rain)", async () => {
  const p = new OpenMeteoProvider({
    url: "https://om.test",
    fetchImpl: async () =>
      json(200, {
        timezone: "Asia/Kolkata",
        hourly: { time: ["2026-10-01T00:00", "2026-10-01T01:00"], temperature_2m: [20, 24], relative_humidity_2m: [70, 90], precipitation: [0, 1.5] },
      }),
  });
  const out = await p.forecast(28.6, 77.2, 1);
  assert.equal(out.hourly.length, 2);
  const [d] = summarizeDaily(out.hourly);
  assert.deepEqual(d, { date: "2026-10-01", temp_min_c: 20, temp_max_c: 24, humidity_mean_pct: 80, rain_mm: 1.5, hours: 2 });
});

test("weather: MET Norway fallback sends an identifying User-Agent and shifts UTC to local time", async () => {
  let ua;
  const now = Date.now();
  const iso = (h) => new Date(now + h * 3600000).toISOString().slice(0, 13) + ":00:00Z";
  const p = new MetNorwayProvider({
    url: "https://met.test",
    userAgent: "AgriSightAI/2.0 test@college.edu",
    fetchImpl: async (url, init) => {
      ua = init.headers["User-Agent"];
      assert.match(url, /lat=28\.61&lon=77\.21/);
      return json(200, {
        properties: {
          timeseries: [
            { time: iso(1), data: { instant: { details: { air_temperature: 30, relative_humidity: 60 } }, next_1_hours: { details: { precipitation_amount: 0.4 } } } },
            { time: iso(2), data: { instant: { details: { air_temperature: 31, relative_humidity: 55 } } } }, // no next_1_hours -> skipped
          ],
        },
      });
    },
  });
  const out = await p.forecast(28.61, 77.21, 2);
  assert.equal(ua, "AgriSightAI/2.0 test@college.edu");
  assert.equal(out.hourly.length, 1);
  assert.equal(out.hourly[0].precipitation_mm, 0.4);
  assert.match(out.attribution, /MET Norway/);
  assert.equal(approxUtcOffsetMinutes(77.21, 28.61), 330); // IST everywhere in India
  assert.equal(approxUtcOffsetMinutes(15), 60); // elsewhere: from longitude (15° = 1 h)
});

test("weather service: falls back to the second provider, then serves the last good forecast marked stale", async () => {
  let primaryUp = true;
  const primary = { name: "a", forecast: async () => (primaryUp ? { available: true, attribution: "A", hourly: HOURLY(24) } : Promise.reject(Object.assign(new Error("x"), { reason: "timeout" }))) };
  const secondary = { name: "b", forecast: async () => Promise.reject(Object.assign(new Error("y"), { reason: "http_503" })) };
  const svc = new WeatherService([primary, secondary], 0.001, { staleMaxSeconds: 3600 });
  const fresh = await svc.forecast(28.6, 77.2);
  assert.equal(fresh.available, true);
  assert.equal(fresh.stale, false);
  primaryUp = false;
  await new Promise((r) => setTimeout(r, 5)); // let the 1 ms cache expire
  const stale = await svc.forecast(28.6, 77.2);
  assert.equal(stale.available, true);
  assert.equal(stale.stale, true);
  assert.deepEqual(stale.tried.map((t) => t.reason), ["timeout", "http_503"]);

  const svc2 = new WeatherService([primary, { name: "c", forecast: async () => ({ available: true, attribution: "C", hourly: HOURLY(24) }) }], 60);
  const viaFallback = await svc2.forecast(1, 2);
  assert.equal(viaFallback.attribution, "C");
  assert.equal(viaFallback.tried[0].provider, "a");

  const dead = new WeatherService([secondary], 60);
  const none = await dead.forecast(3, 4);
  assert.equal(none.available, false);
  assert.equal(none.reason, "http_503");
});

// ---------------- shops ----------------
test("overpass: name search in English + Hindi, failover to the next server on 504, de-duplicated results", async () => {
  const hits = [];
  let body;
  const p = new OverpassShopProvider({
    urls: ["https://busy.test/api", "https://ok.test/api"],
    userAgent: "ua",
    retryDelayMs: 0,
    fetchImpl: async (url, init) => {
      hits.push(url);
      body = decodeURIComponent(init.body);
      if (url.includes("busy")) return json(504, {});
      return json(200, {
        elements: [
          { type: "node", id: 1, lat: 26.85, lon: 80.95, tags: { shop: "yes", name: "Kisan Khad Beej Bhandar" } },
          { type: "node", id: 1, lat: 26.85, lon: 80.95, tags: { shop: "yes", name: "Kisan Khad Beej Bhandar" } },
          { type: "way", id: 2, center: { lat: 26.847, lon: 80.946 }, tags: { shop: "agrarian", name: "Agro Centre", mobile: "+91 99" } },
        ],
      });
    },
  });
  const shops = await p.search({ lat: 26.847, lng: 80.946, radiusM: 5000, limit: 10 });
  assert.deepEqual(hits, ["https://busy.test/api", "https://ok.test/api"]);
  assert.match(body, /"shop"="agrarian"\]\(around:5000,26.847,80.946\)/);
  assert.match(body, /\["name"~"[^"]*krishi[^"]*",i\]/);
  assert.ok(body.includes("कृषि") && body.includes("बीज"));
  assert.ok(AGRI_NAME_TERMS.includes("khad"));
  assert.deepEqual(shops.map((s) => s.name), ["Agro Centre", "Kisan Khad Beej Bhandar"]);
  assert.equal(shops[0].phone, "+91 99");
});

test("overpass: all servers down -> ProviderError with the reason of each server", async () => {
  const p = new OverpassShopProvider({ urls: ["https://a.test", "https://b.test"], userAgent: "ua", retryDelayMs: 0, fetchImpl: async () => json(429, {}) });
  await assert.rejects(p.search({ lat: 1, lng: 2, radiusM: 1000, limit: 5 }), (e) => e.reason === "http_429" && e.tried.length === 2);
});

test("shop finder widens the radius 5 -> 15 -> 30 km until something is found", async () => {
  const radii = [];
  const provider = { name: "f", attribution: "x", search: async ({ radiusM }) => (radii.push(radiusM), radiusM >= 30000 ? [{ id: "s", name: "Far", distance_m: 25000 }] : []) };
  const out = await new ShopFinder(provider, { radii: [5000, 15000, 30000], ttlSeconds: 60 }).find(26.8, 80.9);
  assert.deepEqual(radii, [5000, 15000, 30000]);
  assert.equal(out.searched_radius_m, 30000);
  assert.equal(out.shops.length, 1);
  const fail = await new ShopFinder({ name: "g", search: async () => Promise.reject(Object.assign(new Error("z"), { reason: "timeout" })) }, { radii: [5000] }).find(1, 2);
  assert.equal(fail.provider_error, true);
  assert.equal(fail.reason, "timeout");
  assert.equal(userAgentIsPlaceholder("AgriSightAI/2.0 (college project; contact: you@example.com)"), true);
  assert.equal(userAgentIsPlaceholder("AgriSightAI/2.0 (contact: pranshu@college.edu)"), false);
});

// ---------------- farmer endpoints ----------------
function farmerApp({ weather, shopProvider } = {}) {
  return createApp({
    db,
    farmer: {
      weather,
      shopFinder: new ShopFinder(shopProvider || { name: "f", attribution: "x", search: async () => [] }, { radii: [5000], ttlSeconds: 60 }),
      helpDirectory: new HelpCenterDirectory(fs.mkdtempSync(path.join(os.tmpdir(), "hc-"))),
      geocoder: { attribution: "x", search: async (q) => (q === "Nowhere" ? [] : [{ name: `${q}, Uttar Pradesh`, lat: 26.9, lng: 81.2 }]) },
    },
  });
}

test("farmer shops: never empty -- Kisan Call Centre and KVK finder are always included", async () => {
  const res = await request(farmerApp()).get("/api/farmer/shops?lat=26.84&lng=80.94");
  assert.equal(res.status, 200);
  assert.equal(res.body.shops.length, 0);
  assert.equal(res.body.office_fallback, true);
  assert.equal(res.body.kisan_call_centre.phone, "1800-180-1551");
  assert.match(res.body.kisan_call_centre.source_url, /mkisan\.gov\.in/);
  assert.match(res.body.kvk_finder_url, /kvk\.icar\.gov\.in/);
});

test("farmer weather: by location or typed village, 7-day summary, clear errors", async () => {
  const calls = [];
  const weather = { forecast: async (lat, lng, days) => (calls.push([lat, lng, days]), { available: true, source: "t", attribution: "T", fetched_at: "2026-10-30T10:00:00Z", hourly: HOURLY(48) }) };
  const app = farmerApp({ weather });
  const a = await request(app).get("/api/farmer/weather?lat=26.84&lng=80.94");
  assert.equal(a.status, 200);
  assert.equal(a.body.days.length, 2);
  assert.equal(a.body.reason, null);
  assert.match(a.body.note, /does not mean the plant is infected/);
  const b = await request(app).get("/api/farmer/weather?place=Barabanki");
  assert.equal(b.body.place, "Barabanki, Uttar Pradesh");
  assert.deepEqual(calls[1].slice(0, 2), [26.9, 81.2]);
  assert.equal((await request(app).get("/api/farmer/weather?place=Nowhere")).status, 404);
  assert.equal((await request(app).get("/api/farmer/weather")).status, 400);
  const down = farmerApp({ weather: { forecast: async () => ({ available: false, reason: "dns", hourly: [] }) } });
  const c = await request(down).get("/api/farmer/weather?lat=26.84&lng=80.94");
  assert.equal(c.body.available, false);
  assert.equal(c.body.reason, "dns");
});

// ---------------- provider health ----------------
test("provider health is admin-only and reports each provider's reason", async () => {
  const app = createApp({
    db,
    admin: {
      providerChecks: [
        async () => ({ name: "open-meteo", kind: "weather", ok: true, latency_ms: 5, reason: null, detail: "24 hours" }),
        async () => ({ name: "overpass: a", kind: "shops", ok: false, latency_ms: 9, reason: "http_504", detail: "" }),
      ],
    },
  });
  await makeUser(db, { email: "ph-admin@example.com", role: "admin" });
  await makeUser(db, { email: "ph-user@example.com" });
  const admin = await login(app, "ph-admin@example.com");
  const user = await login(app, "ph-user@example.com");
  assert.equal((await request(app).get("/api/health/providers")).status, 401);
  assert.equal((await request(app).get("/api/health/providers").set("Authorization", `Bearer ${user.token}`)).status, 403);
  const res = await request(app).get("/api/health/providers").set("Authorization", `Bearer ${admin.token}`);
  assert.equal(res.status, 200);
  assert.equal(res.body.all_ok, false);
  assert.deepEqual(res.body.results.map((r) => r.reason), [null, "http_504"]);
  const direct = await checkProviders([async () => ({ ok: true })]);
  assert.equal(direct.all_ok, true);
});

// ---------------- phone access ----------------
test("CORS: exact allow-list, plus private LAN origins only when enabled (dev)", () => {
  const list = ["http://localhost:5173"];
  assert.equal(isAllowedOrigin("http://localhost:5173", { list, allowLan: false }), true);
  assert.equal(isAllowedOrigin("https://192.168.1.20:5173", { list, allowLan: false }), false);
  assert.equal(isAllowedOrigin("https://192.168.1.20:5173", { list, allowLan: true }), true);
  assert.equal(isAllowedOrigin("http://10.1.2.3:5173", { list, allowLan: true }), true);
  assert.equal(isAllowedOrigin("http://172.32.0.1:5173", { list, allowLan: true }), false);
  assert.equal(isAllowedOrigin("https://evil.example", { list, allowLan: true }), false);
  assert.equal(isAllowedOrigin(undefined, { list, allowLan: false }), true);
});

// ---------------- KVK / office importer ----------------
test("help-centre CSV importer: quotes, validation, template rows refused, merge by name+district", () => {
  const csv = [
    "name,name_local,type,district,state,address,phone,lat,lng,source_url,verified_on",
    '"KVK Lucknow, Unit 2",,kvk,Lucknow,Uttar Pradesh,"Road 1, Lucknow",0522-000,26.85,80.95,https://kvk.icar.gov.in/x,2026-10-01',
    "No Source KVK,,kvk,Agra,Uttar Pradesh,,,,,,2026-10-01",
    "EXAMPLE Krishi Vigyan Kendra (not real),,kvk,X,Y,,,,,https://kvk.icar.gov.in/,2026-10-01",
    "Bad Type,,shop,Agra,Uttar Pradesh,,,,,https://x.gov.in,2026-10-01",
  ].join("\n");
  assert.equal(parseCsv(csv)[1][0], "KVK Lucknow, Unit 2");
  const { byState, errors } = rowsToCenters(csv);
  assert.equal(errors.length, 3);
  assert.deepEqual(errors.map((e) => e.line), [3, 4, 5]);
  assert.equal(stateSlug("Uttar Pradesh"), "uttar_pradesh");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hcimp-"));
  mergeIntoDir(byState, dir);
  mergeIntoDir(byState, dir); // re-import replaces, doesn't duplicate
  const doc = JSON.parse(fs.readFileSync(path.join(dir, "uttar_pradesh.json"), "utf-8"));
  assert.equal(doc.centers.length, 1);
  assert.equal(doc.centers[0].lat, 26.85);
  const loaded = new HelpCenterDirectory(dir).nearest(26.85, 80.95, 3);
  assert.equal(loaded[0].name, "KVK Lucknow, Unit 2");
});
