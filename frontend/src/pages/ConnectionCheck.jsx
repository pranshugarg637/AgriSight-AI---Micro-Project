import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { BACKEND_URL } from "../api/http";
import "./account/AccountLayout.css";

/**
 * Connection check (troubleshooting page, /check). Shows, in plain words,
 * whether this phone/browser can use the camera and location, and whether the
 * backend, ML service and local AI (Ollama) are reachable -- with the reason
 * when something fails. Nothing here is stored or sent anywhere.
 */

const OK = "ok";
const FAIL = "fail";
const WARN = "warn";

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

export function secureContextState(win = window) {
  if (win.isSecureContext) return { state: OK, detail: "secure" };
  return { state: FAIL, detail: "insecure" };
}

export default function ConnectionCheck() {
  const { t } = useTranslation();
  const [secure] = useState(() => secureContextState());
  const [camera, setCamera] = useState({ state: null, detail: "" });
  const [location, setLocation] = useState({ state: null, detail: "" });
  const [server, setServer] = useState({ backend: null, ml: null, llm: null, detail: "" });

  const checkServer = useCallback(async () => {
    setServer({ backend: null, ml: null, llm: null, detail: "" });
    try {
      const res = await fetch(`${BACKEND_URL}/api/health`, { cache: "no-store" });
      const data = await res.json();
      const ml = data?.ml_service || {};
      setServer({
        backend: OK,
        ml: ml.model_loaded ? OK : ml.status === "unreachable" ? FAIL : WARN,
        llm: ml.llm_reachable ? OK : FAIL,
        mlDetail: ml.model_loaded ? t("check.modelLoaded") : ml.detail || t("check.modelNotLoaded"),
        llmDetail: ml.llm_reachable ? t("check.llmOk") : t("check.llmDown"),
        kb: ml.knowledge_base_ready,
      });
    } catch {
      setServer({
        backend: FAIL,
        ml: FAIL,
        llm: FAIL,
        detail: t("check.backendDown", { url: `${BACKEND_URL || window.location.origin}/api/health` }),
      });
    }
  }, [t]);

  useEffect(() => {
    checkServer();
    if (!navigator.mediaDevices?.getUserMedia) {
      setCamera({ state: FAIL, detail: window.isSecureContext ? t("check.cameraUnsupported") : t("check.needHttps") });
    } else {
      setCamera({ state: WARN, detail: t("check.cameraTapToTest") });
    }
    if (!navigator.geolocation) setLocation({ state: FAIL, detail: t("check.locationUnsupported") });
    else if (!window.isSecureContext) setLocation({ state: FAIL, detail: t("check.needHttps") });
    else setLocation({ state: WARN, detail: t("check.locationTapToTest") });
  }, [checkServer, t]);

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
          <button type="button" className="btn btn--ghost" onClick={checkServer}>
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
