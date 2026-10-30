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

