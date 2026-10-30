/**
 * Prepare a photo for upload on slow rural networks:
 *  - longest side at most `maxSide` px (default 1600),
 *  - JPEG at `quality` (default 0.85),
 *  - EXIF orientation applied (createImageBitmap imageOrientation:"from-image"),
 *    so a portrait phone photo is not sent sideways.
 * Small images are returned unchanged. If the browser cannot decode or draw
 * (old browser, test environment), the original file is returned -- the
 * server still validates size and type, so this is only an optimisation.
 */
export const UPLOAD_MAX_SIDE = 1600;
export const UPLOAD_JPEG_QUALITY = 0.85;
const SMALL_ENOUGH_BYTES = 600 * 1024;

export function targetSize(width, height, maxSide = UPLOAD_MAX_SIDE) {
  const longest = Math.max(width, height);
  if (!longest || longest <= maxSide) return { width, height, scaled: false };
  const k = maxSide / longest;
  return { width: Math.round(width * k), height: Math.round(height * k), scaled: true };
}

export async function prepareForUpload(file, { maxSide = UPLOAD_MAX_SIDE, quality = UPLOAD_JPEG_QUALITY, doc = globalThis.document } = {}) {
  if (!file || typeof createImageBitmap !== "function" || !doc?.createElement) return file;
  let bitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    return file;
  }
  try {
    const { width, height, scaled } = targetSize(bitmap.width, bitmap.height, maxSide);
    const isJpeg = /jpe?g$/i.test(file.type || "");
    if (!scaled && isJpeg && file.size <= SMALL_ENOUGH_BYTES) return file;
    const canvas = doc.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return file;
    ctx.drawImage(bitmap, 0, 0, width, height);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", quality));
    if (!blob || blob.size === 0) return file;
    if (!scaled && blob.size >= file.size) return file;
    return new File([blob], "leaf.jpg", { type: "image/jpeg" });
  } catch {
    return file;
  } finally {
    bitmap?.close?.();
  }
}

/** Draw the current video frame scaled to at most `maxSide` and encode it as JPEG. */
export function captureVideoFrame(video, { maxSide = UPLOAD_MAX_SIDE, quality = UPLOAD_JPEG_QUALITY, doc = globalThis.document } = {}) {
  return new Promise((resolve) => {
    if (!video?.videoWidth) return resolve(null);
    const { width, height } = targetSize(video.videoWidth, video.videoHeight, maxSide);
    const canvas = doc.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return resolve(null);
    ctx.drawImage(video, 0, 0, width, height);
    canvas.toBlob((blob) => resolve(blob ? new File([blob], "leaf.jpg", { type: "image/jpeg" }) : null), "image/jpeg", quality);
  });
}
