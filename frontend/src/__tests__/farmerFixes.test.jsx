import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, act } from "@testing-library/react";
import FarmerApp from "../farmer/FarmerApp";
import HelpFinder from "../farmer/HelpFinder";
import { saveLastResults, weatherReasonKey } from "../farmer/helpData";
import WeatherCard from "../farmer/WeatherCard";
import CameraCapture from "../farmer/CameraCapture";
import { cameraUnavailableReason } from "../farmer/cameraSupport";
import ConnectionCheck from "../pages/ConnectionCheck";
import { secureContextState } from "../pages/connectionChecks";
import { targetSize, prepareForUpload } from "../farmer/imagePrep";
import { createMetricsRecorder, isCaptureDebugEnabled } from "../farmer/captureRecorder";
import * as farmerApi from "../farmer/api";
import * as queue from "../offline/queue";
import { renderWithProviders } from "../test-utils";
import { BACKEND_URL } from "../api/http";

const BUNDLE = { language: "en", prompts: {}, classes: {}, unreviewed: [], available_clips: [] };
const fakePlayer = () => ({ play: vi.fn(() => Promise.resolve(true)), replay: vi.fn(), stop: vi.fn(), setBundle: vi.fn(), setCaptionListener: vi.fn() });

beforeEach(() => {
  vi.restoreAllMocks();
  global.URL.createObjectURL = vi.fn(() => "blob:leaf");
  global.URL.revokeObjectURL = vi.fn();
  vi.spyOn(farmerApi, "getScriptBundle").mockResolvedValue(BUNDLE);
});

describe("phone access", () => {
  it("API calls are same-origin by default (no http://localhost:5000 on phones)", () => {
    expect(BACKEND_URL).toBe("");
  });

  it("explains an insecure page instead of a generic camera error", () => {
    expect(cameraUnavailableReason({ isSecureContext: false, navigator: {} })).toBe("insecure");
    expect(cameraUnavailableReason({ isSecureContext: true, navigator: {} })).toBe("unsupported");
    expect(cameraUnavailableReason({ isSecureContext: true, navigator: { mediaDevices: { getUserMedia() {} } } })).toBe(null);
    expect(cameraUnavailableReason(window, { name: "NotAllowedError" })).toBe("denied");
    expect(cameraUnavailableReason(window, { name: "NotReadableError" })).toBe("unavailable");
    expect(secureContextState({ isSecureContext: true }).state).toBe("ok");
    expect(secureContextState({ isSecureContext: false }).state).toBe("fail");
  });

  it("connection check shows backend, model and Ollama status with reasons", async () => {
    global.fetch = vi.fn().mockResolvedValue({ json: async () => ({ backend: "ok", ml_service: { model_loaded: true, llm_reachable: false } }) });
    renderWithProviders(<ConnectionCheck />, { route: "/check" });
    expect(await screen.findByText(/disease model is loaded/i)).toBeInTheDocument();
    expect(screen.getByText(/Ollama is not running/i)).toBeInTheDocument();
    expect(global.fetch).toHaveBeenCalledWith("/api/health", expect.anything());
  });

  it("connection check says what to do when the server does not answer", async () => {
    global.fetch = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    renderWithProviders(<ConnectionCheck />, { route: "/check" });
    expect((await screen.findAllByText(/did not answer/i)).length).toBeGreaterThan(0);
  });
});

describe("photo preparation", () => {
  it("scales the longest side to 1600 px and keeps the aspect ratio", () => {
    expect(targetSize(4000, 3000)).toEqual({ width: 1600, height: 1200, scaled: true });
    expect(targetSize(3000, 4000)).toEqual({ width: 1200, height: 1600, scaled: true });
    expect(targetSize(1280, 960)).toEqual({ width: 1280, height: 960, scaled: false });
  });

  it("returns the original file when the browser cannot decode (never blocks the upload)", async () => {
    const f = new File([new Uint8Array([1, 2, 3])], "x.jpg", { type: "image/jpeg" });
    const saved = global.createImageBitmap;
    global.createImageBitmap = undefined;
    expect(await prepareForUpload(f)).toBe(f);
    global.createImageBitmap = vi.fn().mockRejectedValue(new Error("decode"));
    expect(await prepareForUpload(f)).toBe(f);
    global.createImageBitmap = saved;
  });
});

describe("camera capture", () => {
  it("pushes the manual shutter forward when auto-capture has not fired", async () => {
    vi.useFakeTimers();
    const track = { stop: vi.fn(), getCapabilities: () => ({}) };
    const stream = { getTracks: () => [track], getVideoTracks: () => [track] };
    Object.defineProperty(window, "isSecureContext", { value: true, configurable: true });
    Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia: vi.fn().mockResolvedValue(stream) }, configurable: true });
    window.HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue();
    const onPrompt = vi.fn();
    render(<CameraCapture onCapture={() => {}} onPrompt={onPrompt} manualHintAfterMs={8000} />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    await act(async () => {
      vi.advanceTimersByTime(8100);
    });
    expect(screen.getByText(/Press the big button/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Take photo/i }).className).toMatch(/fcam__shutter--hint/);
    vi.useRealTimers();
  });

  it("capture recorder collects frame metrics for threshold tuning", () => {
    let t = 1000;
    const rec = createMetricsRecorder({ thresholds: { minBrightness: 55 }, now: () => t, nav: { userAgent: "test" } });
    rec.add({ ok: false, reason: "blurry", metrics: { brightness: 80.04, sharpness: 12.3, leafRatio: 0.512, motion: Infinity } });
    t = 1333;
    rec.add({ ok: true, reason: null, metrics: { brightness: 90, sharpness: 70, leafRatio: 0.6, motion: 2 } });
    const out = rec.toJSON();
    expect(out.kind).toBe("agrisight_capture_metrics");
    expect(out.frame_count).toBe(2);
    expect(out.frames[0]).toMatchObject({ t_ms: 0, brightness: 80, leaf_ratio: 0.512, motion: null, reason: "blurry" });
    expect(out.frames[1].t_ms).toBe(333);
  });

  it("debug mode is opt-in per phone", () => {
    const store = new Map();
    const win = { location: { search: "?debug=1" }, localStorage: { setItem: (k, v) => store.set(k, v), getItem: (k) => store.get(k) ?? null, removeItem: (k) => store.delete(k) } };
    expect(isCaptureDebugEnabled(win)).toBe(true);
    win.location.search = "";
    expect(isCaptureDebugEnabled(win)).toBe(true);
    win.location.search = "?debug=0";
    expect(isCaptureDebugEnabled(win)).toBe(false);
  });
});

describe("upload failure", () => {
  it("keeps the photo and offers try again / save for later / retake", async () => {
    const predict = vi
      .spyOn(farmerApi, "farmerPredict")
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce({ confidence_level: "unreliable", unreliable_reason: "low_confidence", alternatives: [] });
    renderWithProviders(<FarmerApp player={fakePlayer()} />, { route: "/farmer" });
    const file = new File([new Uint8Array([0xff, 0xd8, 0xff])], "leaf.jpg", { type: "image/jpeg" });
    fireEvent.change(screen.getByTestId("farmer-gallery"), { target: { files: [file] } });
    expect(await screen.findByRole("button", { name: /Try again/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Save and check later/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Take a new photo/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Try again/i }));
    await waitFor(() => expect(predict).toHaveBeenCalledTimes(2));
    expect(predict.mock.calls[1][0]).toBe(predict.mock.calls[0][0]); // same photo, no retake needed
  });

  it("save for later puts the photo in the offline queue", async () => {
    vi.spyOn(farmerApi, "farmerPredict").mockRejectedValue(new TypeError("Failed to fetch"));
    const enqueue = vi.spyOn(queue, "enqueuePhoto").mockResolvedValue(1);
    vi.spyOn(queue, "flushQueue").mockResolvedValue([]);
    renderWithProviders(<FarmerApp player={fakePlayer()} />, { route: "/farmer" });
    fireEvent.change(screen.getByTestId("farmer-gallery"), { target: { files: [new File([new Uint8Array([1])], "a.jpg", { type: "image/jpeg" })] } });
    fireEvent.click(await screen.findByRole("button", { name: /Save and check later/i }));
    await waitFor(() => expect(enqueue).toHaveBeenCalled());
    expect(await screen.findByText(/saved on this phone/i)).toBeInTheDocument();
  });
});

describe("help finder never empty", () => {
  it("always shows the Kisan Call Centre and the KVK finder, even with no shops and no offices", async () => {
    vi.spyOn(farmerApi, "getPositionOnce").mockResolvedValue({ lat: 26.8, lng: 80.9 });
    vi.spyOn(farmerApi, "getShops").mockResolvedValue({ shops: [], offices: [], office_fallback: true });
    render(<HelpFinder onBack={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Yes, use my location/i }));
    expect(await screen.findByText(/Kisan Call Centre/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Dial helpline 1800-180-1551/i })).toHaveAttribute("href", "tel:18001801551");
    expect(screen.getByRole("link", { name: /nearest KVK/i })).toHaveAttribute("href", expect.stringContaining("kvk.icar.gov.in"));
  });

  it("offline: shows the last saved list instead of an error page", async () => {
    saveLastResults({ shops: [{ id: "s1", name: "Kisan Seeds", distance_m: 1200 }], offices: [] });
    vi.spyOn(farmerApi, "getPositionOnce").mockResolvedValue({ lat: 26.8, lng: 80.9 });
    vi.spyOn(farmerApi, "getShops").mockRejectedValue(new TypeError("Failed to fetch"));
    render(<HelpFinder primary="shops" onBack={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Yes, use my location/i }));
    expect(await screen.findByText("Kisan Seeds")).toBeInTheDocument();
    expect(screen.getByText(/showing the list saved on/i)).toBeInTheDocument();
    expect(screen.getByText(/Kisan Call Centre/i)).toBeInTheDocument();
  });

  it("explains a busy shop search", async () => {
    vi.spyOn(farmerApi, "getPositionOnce").mockResolvedValue({ lat: 26.8, lng: 80.9 });
    vi.spyOn(farmerApi, "getShops").mockResolvedValue({ shops: [], offices: [], office_fallback: true, provider_error: true, reason: "http_504" });
    render(<HelpFinder onBack={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Yes, use my location/i }));
    expect(await screen.findByText(/Shop search is busy/i)).toBeInTheDocument();
  });
});

describe("weather card", () => {
  it("fetches nothing until asked, then shows 7-day summary for a typed village", async () => {
    const get = vi.spyOn(farmerApi, "getWeather").mockResolvedValue({
      available: true,
      place: "Barabanki, Uttar Pradesh",
      fetched_at: "2026-10-30T10:00:00Z",
      attribution: "Weather data by Open-Meteo.com (CC BY 4.0)",
      days: [{ date: "2026-10-30", temp_min_c: 18, temp_max_c: 29, humidity_mean_pct: 71, rain_mm: 0.4 }],
    });
    render(<WeatherCard />);
    expect(get).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /Weather for my place/i }));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Barabanki" } });
    fireEvent.click(screen.getByRole("button", { name: "🔍" }));
    expect(await screen.findByText(/Barabanki, Uttar Pradesh/)).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith({ place: "Barabanki" });
    expect(screen.getByText(/18–29°C/)).toBeInTheDocument();
    expect(screen.getByText(/does not mean your crop has a disease/i)).toBeInTheDocument();
    expect(screen.getByText(/Open-Meteo/)).toBeInTheDocument();
  });

  it("turns provider reason codes into plain messages", async () => {
    expect(weatherReasonKey("timeout")).toBe("farmer.weather.reason.timeout");
    expect(weatherReasonKey("dns")).toBe("farmer.weather.reason.network");
    expect(weatherReasonKey("http_503")).toBe("farmer.weather.reason.busy");
    vi.spyOn(farmerApi, "getWeather").mockResolvedValue({ available: false, reason: "timeout", days: [] });
    render(<WeatherCard />);
    fireEvent.click(screen.getByRole("button", { name: /Weather for my place/i }));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Agra" } });
    fireEvent.click(screen.getByRole("button", { name: "🔍" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/took too long/i);
  });
});
