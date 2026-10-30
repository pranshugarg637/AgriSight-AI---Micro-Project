import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, fireEvent, within } from "@testing-library/react";
import { renderWithProviders, DEMO_USER } from "../test-utils";
import ModelPerformance from "../pages/account/ModelPerformance";
import * as accountApi from "../api/account";
import { classRows, weakestKeys, rowNormalize, filterRows, sortRows, compareRows, rowsToCsv, intensity, subMatrix, hasQuestionSet } from "../pages/account/modelPerformance";

/*
 * TEST FIXTURE ONLY (not real results). Hand-computed 3-class example:
 *              predicted A  B  C
 *   actual A            45  3  2   (50)
 *   actual B             6 24  0   (30)
 *   actual C             0  0 20   (20)
 * A: P=45/51=0.8824 R=0.90 ; B: P=24/27=0.8889 R=0.80 ; C: P=20/22=0.9091 R=1.0
 */
const CM = [
  [45, 3, 2],
  [6, 24, 0],
  [0, 0, 20],
];
const FIXTURE = {
  class_names: ["Tomato___Early_blight", "Tomato___Late_blight", "Tomato___healthy"],
  confusion_matrix: CM,
  accuracy: 0.89,
  f1_macro: (0.8911 + 0.8421 + 0.9524) / 3,
  f1_weighted: 0.8899,
  balanced_accuracy: 0.9,
  num_test_samples: 100,
  per_class_metrics: {
    Tomato___Early_blight: { crop: "Tomato", disease: "Early blight", precision: 45 / 51, recall: 0.9, f1: 0.8911, support: 50, tp: 45, fp: 6, fn: 5 },
    Tomato___Late_blight: { crop: "Tomato", disease: "Late blight", precision: 24 / 27, recall: 0.8, f1: 0.8421, support: 30, tp: 24, fp: 3, fn: 6 },
    Tomato___healthy: { crop: "Tomato", disease: "healthy", precision: 20 / 22, recall: 1, f1: 0.9524, support: 20, tp: 20, fp: 2, fn: 0 },
  },
  top_confusions: [
    { true: "Tomato___Late_blight", pred: "Tomato___Early_blight", count: 6, share_of_true: 0.2 },
    { true: "Tomato___Early_blight", pred: "Tomato___Late_blight", count: 3, share_of_true: 0.06 },
  ],
  question_pairs: [["Tomato___Early_blight", "Tomato___Late_blight", true]],
  metadata: { report_id: "fixture", dataset_name: "Fixture", split: "test", model_version: "1.0.0", backbone: "mobilenet_v2", domain: "lab", has_samples: true },
};

describe("model performance maths", () => {
  it("builds class rows with low-support warnings", () => {
    const rows = classRows(FIXTURE);
    expect(rows.map((r) => r.disease)).toEqual(["Early blight", "Late blight", "healthy"]);
    expect(rows[2].lowSupport).toBe(true); // 20 < 30
    expect(rows[0].lowSupport).toBe(false);
  });

  it("row-normalised diagonal equals recall", () => {
    const n = rowNormalize(CM);
    expect(n[0][0]).toBeCloseTo(0.9);
    expect(n[1][1]).toBeCloseTo(0.8);
    expect(n[2][2]).toBeCloseTo(1);
    expect(rowNormalize([[0, 0]])[0]).toEqual([0, 0]);
  });

  it("weakest classes, sorting, filtering, crop zoom, comparison, CSV", () => {
    const rows = classRows(FIXTURE);
    expect([...weakestKeys(rows, 1)]).toEqual(["Tomato___Late_blight"]);
    expect(sortRows(rows, "f1", "asc").map((r) => r.disease)).toEqual(["Late blight", "Early blight", "healthy"]);
    expect(sortRows(rows, "support", "desc")[0].support).toBe(50);
    expect(filterRows(rows, { search: "blight" }).length).toBe(2);
    expect(subMatrix(CM, [0, 1])).toEqual([
      [45, 3],
      [6, 24],
    ]);
    const better = classRows({ ...FIXTURE, per_class_metrics: { ...FIXTURE.per_class_metrics, Tomato___Late_blight: { ...FIXTURE.per_class_metrics.Tomato___Late_blight, f1: 0.9 } } });
    const d = compareRows(rows, better).find((x) => x.key === "Tomato___Late_blight");
    expect(d.f1Delta).toBeCloseTo(0.9 - 0.8421);
    const csv = rowsToCsv(rows, FIXTURE.metadata);
    expect(csv.split("\n")[1]).toBe("class_key,crop,disease,precision,recall,f1,support,tp,fp,fn");
    expect(csv).toContain("Tomato___Late_blight,Tomato,Late blight,0.8889,0.8000,0.8421,30,24,3,6");
    expect(intensity(1, 10, { log: true })).toBeGreaterThan(intensity(1, 10));
    expect(hasQuestionSet(FIXTURE.question_pairs, "Tomato___Late_blight", "Tomato___Early_blight")).toBe(true);
  });
});

describe("Model Performance page", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("shows summary, lab-data warning, class table, matrix and top confusions", async () => {
    vi.spyOn(accountApi, "listModelReports").mockResolvedValue({ reports: [{ report_id: "fixture", dataset_name: "Fixture", split: "test", model_version: "1.0.0" }], default_report_id: "fixture" });
    vi.spyOn(accountApi, "getModelReport").mockResolvedValue(FIXTURE);
    const samples = vi.spyOn(accountApi, "getModelReportSamples").mockResolvedValue({ available: true, total: 1, samples: [{ sample_id: 7, path: "Tomato___Late_blight/x.jpg", top3: [["Tomato___Early_blight", 0.6]] }] });
    renderWithProviders(<ModelPerformance />, { user: { ...DEMO_USER, role: "researcher" } });
    expect(await screen.findByText("89.00%")).toBeInTheDocument();
    expect(screen.getByText(/PlantVillage lab images/i)).toBeInTheDocument();
    const table = screen.getByRole("region", { name: "Class-wise metrics" });
    const bodyRows = within(table).getAllByRole("row").slice(1);
    expect(within(bodyRows[0]).getByText("Late blight")).toBeInTheDocument(); // weakest first
    expect(within(bodyRows[0]).getByText("weak")).toBeInTheDocument();
    expect(screen.getAllByLabelText(/Fewer than 30 test images/).length).toBe(1);
    // sort by support descending
    fireEvent.click(within(table).getByRole("button", { name: /Support/ }));
    fireEvent.click(within(table).getByRole("button", { name: /Support/ }));
    expect(within(within(table).getAllByRole("row")[1]).getByText("Early blight")).toBeInTheDocument();
    // matrix
    expect(screen.getByRole("img", { name: /Confusion matrix, 3 by 3/ })).toBeInTheDocument();
    const cell = screen.getByText(/Actual Tomato: Late blight → predicted Tomato: Early blight: 6 images/, { selector: "title" }).parentElement;
    fireEvent.click(cell);
    expect(await screen.findByText("Tomato___Late_blight/x.jpg")).toBeInTheDocument();
    expect(samples).toHaveBeenCalledWith("fixture", "Tomato___Late_blight", "Tomato___Early_blight");
    // top confusions + question set status
    const top = screen.getByRole("region", { name: "Biggest confusions" });
    expect(within(top).getAllByText(/draft/).length).toBe(2);
  });

  it("empty state explains how to create a report and shows no numbers", async () => {
    vi.spyOn(accountApi, "listModelReports").mockResolvedValue({ reports: [], default_report_id: null });
    renderWithProviders(<ModelPerformance />, { user: { ...DEMO_USER, role: "admin" } });
    expect(await screen.findByText(/No evaluation report has been created yet/)).toBeInTheDocument();
    expect(screen.getByText(/run_evaluation/)).toBeInTheDocument();
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();
  });
});
