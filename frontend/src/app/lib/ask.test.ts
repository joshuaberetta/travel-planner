import { expect, test } from "vitest";
import { answer, ask, asked, split } from "./ask";

test("a question is told apart from what follows from it", () => {
  expect(split("Remove Kit? They lose access.")).toEqual({ title: "Remove Kit?", detail: "They lose access." });
  expect(split("Retirer Kit ? L’accès s’arrête.")).toEqual({ title: "Retirer Kit\u00a0?", detail: "L’accès s’arrête." });
  expect(split("إزالة كيت؟ لن يرى خططك.")).toEqual({ title: "إزالة كيت؟", detail: "لن يرى خططك." });
  expect(split("Delete “Where to? Anywhere”?").detail).toBe("");
  expect(split("Delete “Where to? Anywhere”? It stays gone.").detail).toBe("It stays gone.");
});

test("each question gets one answer, and a new one cancels the last", async () => {
  const first = ask("Remove this?", "Remove", true);
  const second = ask("Leave this?", "Leave");
  expect(await first).toBe(false);
  expect(asked()?.title).toBe("Leave this?");
  answer(true);
  expect(await second).toBe(true);
  expect(asked()).toBeNull();
});
