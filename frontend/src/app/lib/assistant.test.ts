import { describe, expect, it } from "vitest";
import { EMPTY, further, newest, type ChatState, type Turn } from "./assistant";

const turn = (id: number, reply = ""): Turn => ({ id, at: "", asked: `${id}`, reply, status: "done", error: "", context: [], changes: [], items: [], replies: [] });
const state = (ids: number[], more = false): ChatState => ({ ...EMPTY, turns: ids.map((id) => turn(id)), more });
const ids = (s: ChatState) => s.turns.map((x) => x.id);

describe("one conversation read in parts", () => {
  it("puts older messages in front, once each", () => {
    const all = further(state([5, 6], true), state([3, 4, 5], false));
    expect([ids(all), all.more]).toEqual([[3, 4, 5, 6], false]);
  });
  it("keeps what was scrolled back to when the newest part is read again", () => {
    const now = newest(state([1, 2, 5, 6], false), { ...state([5, 6, 7], true), turns: [turn(5), turn(6, "New"), turn(7)] });
    expect([ids(now), now.more, now.turns[3].reply]).toEqual([[1, 2, 5, 6, 7], false, "New"]);
  });
  it("is empty once cleared", () => {
    expect(ids(newest(state([1, 2]), EMPTY))).toEqual([]);
  });
});
