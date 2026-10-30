import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { BACKEND_URL } from "../api/http";
import { secureContextState, OK, FAIL, WARN } from "./connectionChecks";
import "./account/AccountLayout.css";

/**
 * Connection check (troubleshooting page, /check). Shows, in plain words,
 * whether this phone/browser can use the camera and location, and whether the
 * backend, ML service and local AI (Ollama) are reachable -- with the reason
 * when something fails. Nothing here is stored or sent anywhere.
 */


function Row({ label, state, detail }) {
  const { t } = useTranslation();
  const badge = state === OK ? "badge--high" : state === WARN ? "badge--low" : state === FAIL ? "badge--unreliable" : "";
  const text = state === OK ? t("check.ok") : state === WARN ? t("check.warn") : state === FAIL ? t("check.fail") : t("check.checking");
  return (
    <tr>
      <th scope="row">{label}</th>
      <td>
        <span className={`badge ${badge}`}>{text}</span>
      </td>
      <td className="muted">{detail}</td>
    </tr>
  );
}

/** Ask the backend (and through it the ML service and Ollama) how they are. */
async function fetchHealth(t) {
  try {
    const res = await fetch(`${BACKEND_URL}/api/health`, { cache: "no-store" });
    const data = await res.json();
    const ml = data?.ml_service || {};
    return {
      backend: OK,
      ml: ml.model_loaded ? OK : ml.status === "unreachable" ? FAIL : WARN,
      llm: ml.llm_reachable ? OK : FAIL,
      mlDetail: ml.model_loaded ? t("check.modelLoaded") : ml.detail || t("check.modelNotLoaded"),
      llmDetail: ml.llm_reachable ? t("check.llmOk") : t("check.llmDown"),
    };
  } catch {
    const detail = t("check.backendDown", { url: `${BACKEND_URL || window.location.origin}/api/health` });
    return { backend: FAIL, ml: FAIL, llm: FAIL, detail };
  }
}

export default function ConnectionCheck() {
  const { t } = useTranslation();
  const [secure] = useState(() => secureContextState());
  const [camera, setCamera] = useState(() =>
    !navigator.mediaDevices?.getUserMedia
      ? { state: FAIL, detail: window.isSecureContext ? t("check.cameraUnsupported") : t("check.needHttps") }
      : { state: WARN, detail: t("check.cameraTapToTest") }
  );
  const [location, setLocation] = useState(() =>
    !navigator.geolocation
      ? { state: FAIL, detail: t("check.locationUnsupported") }
      : !window.isSecureContext
        ? { state: FAIL, detail: t("check.needHttps") }
        : { state: WARN, detail: t("check.locationTapToTest") }
  );
  const [server, setServer] = useState({ backend: null, ml: null, llm: null, detail: "" });

  useEffect(() => {
    let alive = true;
    fetchHealth(t).then((st) => alive && setServer(st));
    return () => {
      alive = false;
    };
  }, [t]);

  async function testCamera() {
    if (!navigator.mediaDevices?.getUserMedia) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
      stream.getTracks().forEach((tr) => tr.stop());
      setCamera({ state: OK, detail: t("check.cameraOk") });
    } catch (err) {
      const reason = err?.name === "NotAllowedError" ? t("check.cameraDenied") : t("check.cameraError", { name: err?.name || "error" });
      setCamera({ state: FAIL, detail: reason });
    }
  }

  function testLocation() {
    if (!navigator.geolocation) return;
    navigator.geolocation.getCurrentPosition(
      () => setLocation({ state: OK, detail: t("check.locationOk") }),
      (err) =>
        setLocation({
          state: FAIL,
          detail: err?.code === 1 ? t("check.locationDenied") : err?.code === 3 ? t("check.locationTimeout") : t("check.locationError"),
        }),
      { timeout: 15000, maximumAge: 0 }
    );
  }

  return (
    <main className="acct-page">
      <h1>{t("check.title")}</h1>
      <p className="muted">{t("check.intro")}</p>
      <div className="acct-card">
        <table className="table">
          <tbody>
            <Row label={t("check.secure")} state={secure.state} detail={secure.state === OK ? t("check.secureOk") : t("check.needHttps")} />
            <Row label={t("check.camera")} state={camera.state} detail={camera.detail} />
            <Row label={t("check.location")} state={location.state} detail={location.detail} />
            <Row label={t("check.backend")} state={server.backend} detail={server.backend === OK ? t("check.backendOk") : server.detail} />
            <Row label={t("check.ml")} state={server.ml} detail={server.mlDetail || server.detail} />
            <Row label={t("check.llm")} state={server.llm} detail={server.llmDetail || server.detail} />
          </tbody>
        </table>
        <div className="timeline__actions">
          <button type="button" className="btn" onClick={testCamera} disabled={!navigator.mediaDevices?.getUserMedia}>
            {t("check.testCamera")}
          </button>
          <button type="button" className="btn btn--ghost" onClick={testLocation} disabled={!navigator.geolocation}>
            {t("check.testLocation")}
          </button>
          <button
            type="button"
            className="btn btn--ghost"
            onClick={() => {
              setServer({ backend: null, ml: null, llm: null, detail: "" });
              fetchHealth(t).then(setServer);
            }}
          >
            {t("check.recheck")}
          </button>
        </div>
      </div>
      <p className="muted">
        {t("check.address")} <span className="mono">{window.location.origin}</span>
      </p>
      <p>
        <Link to="/farmer">{t("check.backToFarmer")}</Link>
      </p>
    </main>
  );
}
