export const OK = "ok";
export const FAIL = "fail";
export const WARN = "warn";

/** Camera and location only work on HTTPS pages (or localhost). */
export function secureContextState(win = window) {
  if (win.isSecureContext) return { state: OK, detail: "secure" };
  return { state: FAIL, detail: "insecure" };
}
