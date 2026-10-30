import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import * as api from "./api";

const km = (m) => (m < 1000 ? `${m} m` : `${(m / 1000).toFixed(1)} km`);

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

function AlwaysHelp({ data }) {
  const { t } = useTranslation();
  const kcc = data?.kisan_call_centre || KISAN_CALL_CENTRE;
  const kvkUrl = data?.kvk_finder_url || KVK_FINDER_URL;
  return (
    <section className="fhelp__list" aria-label={t("farmer.help.always")}>
      <div className="fhelp__item fhelp__item--office">
        <span className="fhelp__name">
          <span aria-hidden="true">☎️</span> {t("farmer.help.kcc")}
        </span>
        <span className="fhelp__meta">
          {t("farmer.help.kccMeta", { phone: kcc.phone, hours: kcc.hours })}
        </span>
        <span className="fhelp__links">
          <a className="fbtn fbtn--small fbtn--primary" href={`tel:${String(kcc.phone).replace(/[^\d+]/g, "")}`}>
            📞 {t("farmer.help.dialHelpline", { phone: kcc.phone })}
          </a>
          <a className="fbtn fbtn--small" href={kvkUrl} target="_blank" rel="noopener noreferrer">
            🏛️ {t("farmer.help.findKvk")}
          </a>
        </span>
      </div>
    </section>
  );
}

function Place({ place, office }) {
  const { t } = useTranslation();
  return (
    <li className={`fhelp__item ${office ? "fhelp__item--office" : ""}`}>
      <span className="fhelp__name">
        <span aria-hidden="true">{office ? "🏛️" : "🏪"}</span> {place.name || t("farmer.help.unnamedShop")}
      </span>
      <span className="fhelp__meta">
        {place.distance_m != null && <>📍 {km(place.distance_m)} · </>}
        {place.verified_on && <>✔ {t("farmer.help.verified", { date: place.verified_on })} · </>}
        {place.district || place.address || ""}
      </span>
      <span className="fhelp__links">
        {place.phone && (
          <a className="fbtn fbtn--small fbtn--primary" href={`tel:${place.phone.replace(/[^\d+]/g, "")}`}>
            📞 {t("farmer.help.call")}
          </a>
        )}
        {place.map_url && (
          <a className="fbtn fbtn--small" href={place.map_url} target="_blank" rel="noopener noreferrer">
            🗺️ {t("farmer.help.map")}
          </a>
        )}
      </span>
    </li>
  );
}

/**
 * Nearby help. Location is asked for explicitly (spoken + visual), used for
 * one request and never stored. Without consent the farmer picks a
 * state/district (curated offices) or types a village name.
 * For low/unreliable results the agriculture office is listed first.
 */
export default function HelpFinder({ primary = "office", onBack, say }) {
  const { t } = useTranslation();
  const [stage, setStage] = useState("consent"); // consent | locating | results | manual
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [index, setIndex] = useState([]);
  const [stateSlug, setStateSlug] = useState("");
  const [district, setDistrict] = useState("");
  const [village, setVillage] = useState("");
  const [savedAt, setSavedAt] = useState(null);

  useEffect(() => {
    say?.("location_consent");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function searchAt(lat, lng) {
    let res;
    try {
      res = await api.getShops(lat, lng);
    } catch {
      // No internet / server down: show the last saved list (if any) and the helpline.
      const last = loadLastResults();
      setError(t("farmer.help.searchFailed"));
      setData(last?.data || { shops: [], offices: [], office_fallback: true });
      setSavedAt(last?.saved_at || null);
      setStage("results");
      return;
    }
    setSavedAt(null);
    setData(res);
    setStage("results");
    if (res.shops?.length || res.offices?.length) saveLastResults(res);
    say?.(res.office_fallback ? "no_shops_found" : "stock_disclaimer");
  }

  async function useLocation() {
    setError(null);
    setStage("locating");
    try {
      const { lat, lng } = await api.getPositionOnce();
      await searchAt(lat, lng);
    } catch {
      setError(t("farmer.help.locationFailed"));
      openManual();
    }
  }

  async function openManual() {
    setStage("manual");
    try {
      setIndex((await api.getHelpIndex()).states || []);
    } catch {
      setIndex([]);
    }
  }

  async function showDistrict() {
    try {
      const res = await api.getHelpCenters(stateSlug, district);
      setData({ ...res, shops: [], offices: res.centers, office_fallback: true, manual: true });
    } catch {
      setError(t("farmer.help.searchFailed"));
      setData({ shops: [], offices: [], office_fallback: true, manual: true });
    }
    setStage("results");
  }

  async function searchVillage() {
    try {
      const { places } = await api.geocodePlace(village);
      if (!places?.length) return setError(t("farmer.help.placeNotFound"));
      await searchAt(places[0].lat, places[0].lng);
    } catch {
      setError(t("farmer.help.searchFailed"));
    }
  }

  const offices = data?.offices || [];
  const shops = data?.shops || [];
  const officeFirst = primary !== "shops" || shops.length === 0;
  const districts = index.find((s) => s.state_slug === stateSlug)?.districts || [];

  return (
    <main className="fhelp">
      <button type="button" className="fbtn fbtn--big" onClick={onBack}>
        ⬅ {t("common.back")}
      </button>

      {stage === "consent" && (
        <>
          <p className="fq__text">
            <span aria-hidden="true">📍</span> {t("farmer.help.consent")}
          </p>
          <div className="fq__buttons">
            <button type="button" className="fbtn fq__yes" onClick={useLocation} aria-label={t("farmer.help.allow")}>
              ✔
            </button>
            <button type="button" className="fbtn fq__no" onClick={openManual} aria-label={t("farmer.help.deny")}>
              ✖
            </button>
          </div>
        </>
      )}

      {stage === "locating" && (
        <p role="status" className="fq__text">
          {t("common.pleaseWait")}
        </p>
      )}

      {error && (
        <p role="alert" className="farmer__error">
          {error}
        </p>
      )}

      {stage === "manual" && (
        <>
          {index.length > 0 ? (
            <>
              <select aria-label={t("farmer.help.state")} value={stateSlug} onChange={(e) => setStateSlug(e.target.value)}>
                <option value="">{t("farmer.help.state")}</option>
                {index.map((s) => (
                  <option key={s.state_slug} value={s.state_slug}>
                    {s.state}
                  </option>
                ))}
              </select>
              <select aria-label={t("farmer.help.district")} value={district} onChange={(e) => setDistrict(e.target.value)} disabled={!stateSlug}>
                <option value="">{t("farmer.help.district")}</option>
                {districts.map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
              <button type="button" className="fbtn fbtn--big fbtn--primary" disabled={!stateSlug} onClick={showDistrict}>
                🏛️ {t("farmer.help.showOffices")}
              </button>
            </>
          ) : (
            <p className="fhelp__note">{t("farmer.help.noOfficeData")}</p>
          )}
          <label className="fhelp__note">
            {t("farmer.help.village")}
            <input value={village} onChange={(e) => setVillage(e.target.value)} className="fhelp__input" />
          </label>
          <button type="button" className="fbtn fbtn--big" disabled={village.trim().length < 2} onClick={searchVillage}>
            🔍 {t("farmer.help.searchVillage")}
          </button>
          <AlwaysHelp />
        </>
      )}

      {stage === "results" && data && (
        <>
          {savedAt && (
            <p className="fhelp__note" role="status">
              📴 {t("farmer.help.savedResults", { date: savedAt.slice(0, 10) })}
            </p>
          )}
          {data.provider_error && <p className="fhelp__note">{t("farmer.help.shopSearchBusy")}</p>}
          {data.office_fallback && !data.manual && !data.provider_error && <p className="fhelp__note">{t("farmer.help.noShops")}</p>}
          {(officeFirst ? ["offices", "shops"] : ["shops", "offices"]).map((group) =>
            group === "offices" ? (
              offices.length > 0 ? (
                <section key="o" aria-label={t("farmer.help.offices")}>
                  <h2>{t("farmer.help.offices")}</h2>
                  <ul className="fhelp__list">
                    {offices.map((o, i) => (
                      <Place key={`o${i}`} place={o} office />
                    ))}
                  </ul>
                </section>
              ) : (
                <p key="o" className="fhelp__note">
                  {t("farmer.help.noOfficeData")}
                </p>
              )
            ) : shops.length > 0 ? (
              <section key="s" aria-label={t("farmer.help.shops")}>
                <h2>{t("farmer.help.shops")}</h2>
                <p className="fhelp__note" role="note">
                  ⚠️ {t("farmer.help.stockDisclaimer")}
                </p>
                <ul className="fhelp__list">
                  {shops.map((s) => (
                    <Place key={s.id} place={s} />
                  ))}
                </ul>
                {data.attribution && <p className="fhelp__attr">{data.attribution}</p>}
              </section>
            ) : null
          )}
          <AlwaysHelp data={data} />
        </>
      )}
    </main>
  );
}
