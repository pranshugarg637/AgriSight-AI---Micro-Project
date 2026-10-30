/**
 * Capture-tuning recorder (developer tool, see docs/PHONE_TESTING.md).
 *
 * The auto-capture thresholds in frameQuality.js were chosen by hand and have
 * not been tuned on real phone video. This recorder collects the per-frame
 * metrics (brightness, sharpness, leaf ratio, motion) while a tester points
 * the phone at real leaves, and downloads them as a JSON file. Thirty or so
 * such recordings (sun, shade, indoors, different phones) are the evidence
 * needed to choose better thresholds -- nothing is tuned until they exist.
 *
 * Enable it by opening Farmer Mode with ?debug=1 once (it is remembered on
 * that phone) -- turn it off again with ?debug=0.
 */
export const DEBUG_STORAGE_KEY = "agrisight.captureDebug";

export function isCaptureDebugEnabled(win = globalThis.window) {
  try {
    const params = new URLSearchParams(win?.location?.search || "");
    if (params.get("debug") === "1") win.localStorage.setItem(DEBUG_STORAGE_KEY, "1");
    if (params.get("debug") === "0") win.localStorage.removeItem(DEBUG_STORAGE_KEY);
    return win.localStorage.getItem(DEBUG_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function createMetricsRecorder({ thresholds, now = () => Date.now(), nav = globalThis.navigator } = {}) {
  const started = now();
  const frames = [];
  return {
    add(assessment) {
      const m = assessment.metrics;
      frames.push({
        t_ms: now() - started,
        brightness: round(m.brightness),
        sharpness: round(m.sharpness),
        leaf_ratio: round(m.leafRatio, 3),
        motion: Number.isFinite(m.motion) ? round(m.motion, 2) : null,
        ok: assessment.ok,
        reason: assessment.reason,
      });
    },
    get frames() {
      return frames;
    },
    toJSON() {
      return {
        kind: "agrisight_capture_metrics",
        version: 1,
        recorded_at: new Date(started).toISOString(),
        user_agent: nav?.userAgent || null,
        thresholds,
        frame_count: frames.length,
        frames,
        // Filled in by the tester afterwards (see docs/PHONE_TESTING.md):
        conditions: { light: "sun | shade | indoor", leaf: "", should_capture: null },
      };
    },
    download(doc = globalThis.document) {
      const blob = new Blob([JSON.stringify(this.toJSON(), null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = doc.createElement("a");
      a.href = url;
      a.download = `capture-metrics-${new Date(started).toISOString().replace(/[:.]/g, "-")}.json`;
      doc.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
  };
}

function round(v, d = 1) {
  const k = 10 ** d;
  return Math.round(v * k) / k;
}
