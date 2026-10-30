import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { assessFrame, ANALYSIS_WIDTH, ANALYSIS_HEIGHT, DEFAULT_THRESHOLDS } from "./frameQuality";
import { createCaptureMachine, startAnalysisLoop } from "./captureMachine";
import { captureVideoFrame } from "./imagePrep";
import { createMetricsRecorder, isCaptureDebugEnabled } from "./captureRecorder";

const CUE_ICON = { low_light: "☀️", no_leaf: "🍃", come_closer: "🔍", hold_steady: "✋", steady: "👍", captured: "✅" };

/** Seconds without an automatic photo before the manual shutter is pushed forward. */
export const MANUAL_HINT_AFTER_MS = 8000;

/**
 * Why the camera cannot be used, as a short code the parent turns into a
 * plain-language message: "insecure" (http:// page on a phone),
 * "unsupported" (old browser), "denied" (permission refused),
 * "unavailable" (busy / no camera).
 */
export function cameraUnavailableReason(win = window, err = null) {
  if (err) return err?.name === "NotAllowedError" || err?.name === "SecurityError" ? "denied" : "unavailable";
  if (!win.isSecureContext && !win.navigator?.mediaDevices?.getUserMedia) return "insecure";
  if (!win.navigator?.mediaDevices?.getUserMedia) return "unsupported";
  return null;
}

/**
 * Full-screen rear camera. Analyses ~3 small frames per second locally
 * (sharpness, leaf-likeness, light, motion) and auto-captures ONE still
 * photo when the leaf has been good and steady for a few checks. If that has
 * not happened after ~8 s, the manual shutter is highlighted so the farmer is
 * never stuck. It never streams video to the server.
 */
export default function CameraCapture({
  onCapture,
  onUnavailable,
  onPrompt,
  onGallery,
  requiredGoodFrames = 4,
  manualHintAfterMs = MANUAL_HINT_AFTER_MS,
  thresholds = DEFAULT_THRESHOLDS,
}) {
  const { t } = useTranslation();
  const videoRef = useRef(null);
  const canvasRef = useRef(null);
  const machineRef = useRef(null);
  const prevGray = useRef(null);
  const trackRef = useRef(null);
  const recorderRef = useRef(null);
  const [cue, setCue] = useState("no_leaf");
  const [ready, setReady] = useState(false);
  const [manualHint, setManualHint] = useState(false);
  const [torch, setTorch] = useState({ supported: false, on: false });
  const [debug] = useState(() => isCaptureDebugEnabled());
  const [metrics, setMetrics] = useState(null);
  const [recording, setRecording] = useState(false);

  useEffect(() => {
    let stream = null;
    let stopLoop = () => {};
    let cancelled = false;
    let hintTimer = null;
    machineRef.current = createCaptureMachine({ requiredGoodFrames });

    async function start() {
      const reason = cameraUnavailableReason(window);
      if (reason) {
        onUnavailable?.(reason);
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 960 } },
          audio: false,
        });
      } catch (err) {
        onUnavailable?.(cameraUnavailableReason(window, err));
        return;
      }
      if (cancelled) {
        stream.getTracks().forEach((tr) => tr.stop());
        return;
      }
      const track = stream.getVideoTracks?.()[0] || null;
      trackRef.current = track;
      try {
        const caps = track?.getCapabilities?.();
        if (caps && "torch" in caps) setTorch({ supported: true, on: false });
      } catch {
        /* capabilities not available */
      }
      const video = videoRef.current;
      video.srcObject = stream;
      await video.play().catch(() => {});
      setReady(true);
      stopLoop = startAnalysisLoop(tick, 333);
      hintTimer = setTimeout(() => {
        if (!cancelled && machineRef.current?.state !== "captured") {
          setManualHint(true);
          onPrompt?.("hold_steady");
        }
      }, manualHintAfterMs);
    }

    function grabSmallFrame() {
      const video = videoRef.current;
      const canvas = canvasRef.current;
      if (!video || !canvas || !video.videoWidth) return null;
      canvas.width = ANALYSIS_WIDTH;
      canvas.height = ANALYSIS_HEIGHT;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      ctx.drawImage(video, 0, 0, ANALYSIS_WIDTH, ANALYSIS_HEIGHT);
      return ctx.getImageData(0, 0, ANALYSIS_WIDTH, ANALYSIS_HEIGHT);
    }

    function tick() {
      const frame = grabSmallFrame();
      if (!frame) return;
      const assessment = assessFrame(frame, prevGray.current, thresholds);
      prevGray.current = assessment.gray;
      if (debug) {
        setMetrics(assessment.metrics);
        recorderRef.current?.add(assessment);
      }
      const out = machineRef.current.onFrame(assessment);
      setCue(out.cue);
      if (out.prompt) onPrompt?.(out.prompt);
      if (out.capture) {
        stopLoop();
        captureStill();
      }
    }

    start();
    return () => {
      cancelled = true;
      clearTimeout(hintTimer);
      stopLoop();
      if (stream) stream.getTracks().forEach((tr) => tr.stop());
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function captureStill() {
    const file = await captureVideoFrame(videoRef.current);
    if (file) onCapture(file);
  }

  function manualCapture() {
    if (machineRef.current?.forceCapture()) {
      onPrompt?.("captured");
      captureStill();
    }
  }

  async function toggleTorch() {
    const track = trackRef.current;
    if (!track?.applyConstraints) return;
    try {
      await track.applyConstraints({ advanced: [{ torch: !torch.on }] });
      setTorch((s) => ({ ...s, on: !s.on }));
    } catch {
      setTorch({ supported: false, on: false });
    }
  }

  function toggleRecording() {
    if (!recording) {
      recorderRef.current = createMetricsRecorder({ thresholds });
      setRecording(true);
    } else {
      recorderRef.current?.download();
      recorderRef.current = null;
      setRecording(false);
    }
  }

  const band = cue === "captured" || cue === "steady" ? "green" : cue === "hold_steady" ? "amber" : "red";
  return (
    <div className={`fcam fcam--${band}`}>
      <video ref={videoRef} className="fcam__video" playsInline muted aria-label={t("farmer.cameraView")} />
      <canvas ref={canvasRef} hidden />
      <div className="fcam__frame" aria-hidden="true" />
      <div className="fcam__cue" role="status" aria-live="polite">
        <span className="fcam__cue-icon" aria-hidden="true">
          {CUE_ICON[cue] || "🍃"}
        </span>
        <span className="fcam__cue-text">{manualHint ? t("farmer.cue.manual") : t(`farmer.cue.${cue}`)}</span>
      </div>
      {torch.supported && (
        <button type="button" className="fcam__side fcam__side--left" onClick={toggleTorch} aria-pressed={torch.on} aria-label={t("farmer.torch")}>
          <span aria-hidden="true">{torch.on ? "🔦" : "💡"}</span>
        </button>
      )}
      {onGallery && (
        <button type="button" className="fcam__side fcam__side--right" onClick={onGallery} aria-label={t("farmer.choosePhoto")}>
          <span aria-hidden="true">🖼️</span>
        </button>
      )}
      <button
        type="button"
        className={`fcam__shutter${manualHint ? " fcam__shutter--hint" : ""}`}
        onClick={manualCapture}
        disabled={!ready}
        aria-label={t("farmer.takePhoto")}
      >
        <span aria-hidden="true">📸</span>
      </button>
      {debug && (
        <div className="fcam__debug" data-testid="capture-debug">
          {metrics && (
            <span className="mono">
              light {metrics.brightness.toFixed(0)}/{thresholds.minBrightness} · sharp {metrics.sharpness.toFixed(0)}/{thresholds.minSharpness} · leaf{" "}
              {metrics.leafRatio.toFixed(2)}/{thresholds.minLeafRatio} · move {Number.isFinite(metrics.motion) ? metrics.motion.toFixed(1) : "-"}/
              {thresholds.maxMotion}
            </span>
          )}
          <button type="button" onClick={toggleRecording}>
            {recording ? t("farmer.debug.stopRecording") : t("farmer.debug.record")}
          </button>
        </div>
      )}
    </div>
  );
}
