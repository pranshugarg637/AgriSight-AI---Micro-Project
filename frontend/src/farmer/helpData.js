/** Shared data helpers for Farmer Mode help + weather screens (kept out of component files). */

/** National fallback shown on every help screen (also sent by the server). */
export const KISAN_CALL_CENTRE = { phone: "1800-180-1551", hours: "6:00–22:00", source_url: "https://mkisan.gov.in/Home/AboutKCC" };
export const KVK_FINDER_URL = "https://kvk.icar.gov.in/";
const LAST_RESULTS_KEY = "agrisight.lastHelpResults";

/** Last successful results, kept only on this phone for offline viewing. */
export function saveLastResults(data, store = globalThis.localStorage) {
  try {
    store?.setItem(LAST_RESULTS_KEY, JSON.stringify({ saved_at: new Date().toISOString(), data }));
  } catch {
    /* storage blocked */
  }
}
export function loadLastResults(store = globalThis.localStorage) {
  try {
    const raw = store?.getItem(LAST_RESULTS_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}


const WEATHER_KEY = "agrisight.lastWeather";

export function saveLastWeather(data, store = globalThis.localStorage) {
  try {
    store?.setItem(WEATHER_KEY, JSON.stringify(data));
  } catch {
    /* storage blocked */
  }
}
export function loadLastWeather(store = globalThis.localStorage) {
  try {
    const raw = store?.getItem(WEATHER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

/** Friendly message for a provider reason code. */
export function weatherReasonKey(reason) {
  if (!reason) return null;
  if (reason === "timeout") return "farmer.weather.reason.timeout";
  if (reason === "dns" || reason === "network" || reason === "proxy") return "farmer.weather.reason.network";
  if (String(reason).startsWith("http_")) return "farmer.weather.reason.busy";
  return "farmer.weather.reason.other";
}

