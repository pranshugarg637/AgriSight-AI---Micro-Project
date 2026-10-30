import { authJson, authFetch, parseResponse } from "./http";

export const listPlots = () => authJson("/api/v2/plots");
export const createPlot = (plot) => authJson("/api/v2/plots", { method: "POST", body: plot });
export const deletePlot = (id) => authJson(`/api/v2/plots/${id}`, { method: "DELETE" });
export const getTimeline = (id) => authJson(`/api/v2/plots/${id}/timeline`);
export const deleteScan = (id) => authJson(`/api/v2/scans/${id}`, { method: "DELETE" });
export const disputeScan = (id) => authJson(`/api/v2/scans/${id}/dispute`, { method: "POST" });
export const logAction = (scanId, body) => authJson(`/api/v2/scans/${scanId}/actions`, { method: "POST", body });
export const getReminders = () => authJson("/api/v2/reminders");
export const getRisk = (plotId, coords) =>
  authJson(`/api/v2/risk?plot_id=${plotId}${coords ? `&lat=${coords.lat}&lng=${coords.lng}` : ""}`);
export const getExpertQueue = () => authJson("/api/v2/expert/queue");
export const reviewScan = (id, body) => authJson(`/api/v2/expert/scans/${id}/review`, { method: "POST", body });
export const getAdminMetrics = (days = 30) => authJson(`/api/v2/admin/metrics?days=${days}`);

/** Fetch a protected image as an object URL (Bearer header, so <img src> cannot be used directly). */
export async function fetchImageUrl(path) {
  const res = await authFetch(path);
  if (!res.ok) await parseResponse(res);
  return URL.createObjectURL(await res.blob());
}

/** Live provider status (admin). Slow: it really calls each provider. */
export const getProviderHealth = () => authJson("/api/health/providers");

/** Research dashboard: saved model-performance reports (admin / expert / researcher). */
export const listModelReports = () => authJson("/api/research/model-performance");
export const getModelReport = (id) => authJson(`/api/research/model-performance/${encodeURIComponent(id)}`);
export const getModelReportSamples = (id, trueKey, predKey) =>
  authJson(`/api/research/model-performance/${encodeURIComponent(id)}/samples?true=${encodeURIComponent(trueKey)}&pred=${encodeURIComponent(predKey)}`);

/** Feedback on the written answer: "helped" | "not_helped" | "wrong_disease" (wrong_disease also disputes the scan). */
export const sendAnswerFeedback = (scanId, kind) => authJson(`/api/v2/scans/${scanId}/feedback`, { method: "POST", body: { kind } });

/** Follow-up question about a result (trust-first answer). */
export const askFollowup = (question, candidates) => authJson("/api/v2/followup", { method: "POST", body: { question, candidates } });
export const getReliabilityReport = () => authJson("/api/research/reliability");
