import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { told, useFiles, wasTold } from "./chatfiles";

vi.mock("./router", () => ({ useShared: () => ({ csrf: "x" }) }));

/** Takes a PDF, refuses anything else. */
class Sends {
  upload = {}; status = 0; responseText = ""; onload = () => {};
  open() {} setRequestHeader() {} abort() {}
  send(body: FormData) {
    const ok = (body.get("file") as File).name.endsWith(".pdf");
    this.status = ok ? 200 : 400;
    this.responseText = JSON.stringify(ok ? { id: Math.random() + 1 } : { error: "Not that kind." });
    queueMicrotask(() => this.onload());
  }
}
beforeEach(() => { vi.stubGlobal("XMLHttpRequest", Sends); vi.stubGlobal("fetch", vi.fn().mockResolvedValue({})); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
const files = (...names: string[]) => names.map((n) => new File(["x"], n));

test("a refused file takes no place among the five", async () => {
  const { result } = renderHook(() => useFiles());
  await act(async () => result.current.add(files("1.pdf", "2.pdf", "3.pdf", "4.pdf", "no.txt")));
  expect(result.current.list.at(-1)!.refused).toBe(true);
  await act(async () => result.current.add(files("5.pdf")));
  expect(result.current.full).toBe("");
  expect(result.current.ready).toHaveLength(5);
  await act(async () => result.current.add(files("6.pdf")));
  expect(result.current.full).not.toBe("");
  expect(result.current.ready).toHaveLength(5);
});

test("one that is too large takes none either", async () => {
  const { result } = renderHook(() => useFiles());
  const large = files("large.pdf")[0];
  Object.defineProperty(large, "size", { value: 11 * 1024 * 1024 });
  await act(async () => result.current.add([large, ...files("1.pdf", "2.pdf", "3.pdf", "4.pdf", "5.pdf")]));
  expect(result.current.full).toBe("");
  expect(result.current.ready).toHaveLength(5);
});

test("what was said with the AI off says nothing of when it is on", () => {
  told(5, true);
  expect([wasTold(5, true), wasTold(5)]).toEqual([true, false]);
});
