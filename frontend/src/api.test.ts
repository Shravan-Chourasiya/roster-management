import { describe, expect, it } from "vitest";
import { errorMessage } from "./api";

describe("errorMessage", () => {
  it("prefers a DRF detail message", () => {
    expect(errorMessage({ detail: "Invalid email or password." }, "fallback")).toBe(
      "Invalid email or password.",
    );
  });

  it("flattens field validation errors", () => {
    expect(
      errorMessage(
        { email: ["Enter a valid email address."], month: ["A roster already exists."] },
        "fallback",
      ),
    ).toBe("email: Enter a valid email address. | month: A roster already exists.");
  });

  it("hides Django's __all__ key for model-wide errors", () => {
    expect(
      errorMessage({ __all__: ["Employee with this Company and Employee code already exists."] }, "x"),
    ).toBe("Employee with this Company and Employee code already exists.");
  });

  it("falls back for non-object bodies", () => {
    expect(errorMessage(null, "Request failed")).toBe("Request failed");
    expect(errorMessage("<html>", "Request failed")).toBe("Request failed");
  });
});
