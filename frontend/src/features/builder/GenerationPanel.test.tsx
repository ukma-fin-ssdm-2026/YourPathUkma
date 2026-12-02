// Використання ШІ: Codex додав регресії повідомлень; перевірка: Vitest.
import { describe, expect, it } from "vitest";
import { generationFailureMessage } from "./GenerationPanel";
describe("candidate selection errors", () => {
  it("explains insufficient courses", () => {
    expect(generationFailureMessage("INSUFFICIENT_COURSE_CANDIDATES: details")).toContain("недостатньо дисциплін");
  });
  it("explains the context limit", () => {
    expect(generationFailureMessage("AI_CONTEXT_TOO_LARGE: details")).toContain("допустимий розмір");
  });
  it("does not expose provider errors", () => {
    expect(generationFailureMessage("private provider error")).toBe("Не вдалося згенерувати план. Спробуйте ще раз.");
  });
});
