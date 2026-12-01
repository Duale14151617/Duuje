import { describe, expect, it } from "vitest";
import { insigniaFor } from "./RankInsignia";
import { exportStamp } from "../lib/exportStamp";

describe("rank insignia", () => {
  it("matches the official army names, including the bracketed ones", () => {
    expect(insigniaFor({ name_en: "Saddex Alifle" })).toEqual({ chevrons: 3 });
    expect(insigniaFor({ name_en: "2 Alifle" })).toEqual({ chevrons: 2 });
    expect(insigniaFor({ name_en: "Sarreye Guud (Marshall)" })?.parts).toEqual(["crest", "star", "swords"]);
  });
  it("falls back to the catalogue position in the code, and draws nothing for an unknown rank", () => {
    expect(insigniaFor({ name_en: "Renamed", code: "PA-13" })?.parts).toEqual(["star", "star", "crest"]);
    expect(insigniaFor({ name_en: "Something new", code: "X-9" })).toBeNull();
  });
  it("gives the Commander appointment the Brigadier General board and the Commander-in-Chief the highest one", () => {
    expect(insigniaFor({ name_en: "Commander of the Puntland Defense Forces" })).toEqual(insigniaFor({ name_en: "Sarreye Guuto (General)" }));
    expect(insigniaFor({ name_en: "President / Commander-in-Chief", code: "PA-18" })?.parts).toEqual(["crest", "star", "star", "star", "swords"]);
  });
  it("prefers the name over the code, so renumbering ranks cannot give the wrong badge", () => {
    expect(insigniaFor({ name_en: "Captain", code: "PA-02" })?.parts).toEqual(["star", "star", "star"]);
  });
});

describe("export stamp", () => {
  it("names who exported and when, in UTC", () => {
    expect(exportStamp({ full_name: "A B", username: "ab" }, "Commander", new Date("2026-12-01T14:30:00Z"))).toBe("A B (ab) - Commander - 2026-12-01 1430 UTC");
    expect(exportStamp({ full_name: "A B", username: "ab" }, "", new Date("2026-12-01T14:30:00Z"))).toBe("A B (ab) - 2026-12-01 1430 UTC");
  });
});
