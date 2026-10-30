import { useState } from "react";
import { useTranslation } from "react-i18next";
import * as api from "./api";

const WEATHER_KEY = "agrisight.lastWeather";

function saveLast(data, store = globalThis.localStorage) {
  try {
    store?.setItem(WEATHER_KEY, JSON.stringify(data));
  } catch {
    /* storage blocked */
  }
}
function loadLast(store = globalThis.localStorage) {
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

/**
 * Weather card for Farmer Mode (no login). Nothing is fetched until the farmer
 * asks: location is used once with consent, or a typed village name. Shows a
 * 7-day summary (temperature, humidity, rain). This is a forecast only -- it
 * never says the plant is infected.
 */
export default function WeatherCard() {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState(false);
  const [place, setPlace] = useState("");
  const [busy, setBusy] = useState(false);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  async function load(params) {
    setBusy(true);
    setError(null);
    try {
      const res = await api.getWeather(params);
      setData(res);
      if (res.available) saveLast(res);
      else setError(t(weatherReasonKey(res.reason) || "farmer.weather.reason.other"));
    } catch (err) {
      const last = loadLast();
      if (last) setData({ ...last, stale: true });
      setError(err?.status === 404 ? t("farmer.help.placeNotFound") : t("farmer.weather.reason.network"));
    } finally {
      setBusy(false);
    }
  }

  async function useLocation() {
    try {
      const { lat, lng } = await api.getPositionOnce();
      await load({ lat, lng });
    } catch {
      setError(t("farmer.help.locationFailed"));
    }
  }

  const fmtDay = (iso) => {
    try {
      return new Date(`${iso}T12:00:00`).toLocaleDateString(i18n.language === "hi" ? "hi-IN" : "en-IN", { weekday: "short", day: "numeric" });
    } catch {
      return iso;
    }
  };

  if (!open) {
    return (
      <button type="button" className="fbtn fbtn--small" onClick={() => setOpen(true)}>
        🌦️ {t("farmer.weather.open")}
      </button>
    );
  }

  return (
    <section className="fweather" aria-label={t("farmer.weather.title")}>
      <strong>🌦️ {t("farmer.weather.title")}</strong>
      <div className="fweather__row">
        <button type="button" className="fbtn fbtn--small fbtn--primary" onClick={useLocation} disabled={busy}>
          📍 {t("farmer.weather.useLocation")}
        </button>
      </div>
      <div className="fweather__row">
        <input aria-label={t("farmer.help.village")} placeholder={t("farmer.help.village")} value={place} onChange={(e) => setPlace(e.target.value)} />
        <button type="button" className="fbtn fbtn--small" disabled={busy || place.trim().length < 2} onClick={() => load({ place: place.trim() })}>
          🔍
        </button>
      </div>
      {busy && <p role="status">{t("common.pleaseWait")}</p>}
      {error && (
        <p role="alert" className="fweather__meta">
          ⚠️ {error}
        </p>
      )}
      {data?.available && data.days?.length > 0 && (
        <>
          {data.place && <span className="fweather__meta">📍 {data.place}</span>}
          <ul className="fweather__days">
            {data.days.map((d) => (
              <li key={d.date} className="fweather__day">
                <strong>{fmtDay(d.date)}</strong>
                🌡️ {d.temp_min_c ?? "–"}–{d.temp_max_c ?? "–"}°C
                <br />💧 {d.humidity_mean_pct ?? "–"}%
                <br />🌧️ {d.rain_mm ?? "–"} mm
              </li>
            ))}
          </ul>
          <span className="fweather__meta">
            {data.stale ? `⏱️ ${t("farmer.weather.stale")} ` : ""}
            {data.fetched_at && t("farmer.weather.updated", { time: new Date(data.fetched_at).toLocaleString(i18n.language === "hi" ? "hi-IN" : "en-IN") })}
          </span>
          <span className="fweather__meta">{t("farmer.weather.note")}</span>
          {data.attribution && <span className="fweather__meta">{data.attribution}</span>}
        </>
      )}
    </section>
  );
}
