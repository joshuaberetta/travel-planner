import { act, cleanup, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { canSpeak, useSpeech, voice, words } from "./speech";

class Fake {
  static last: Fake;
  lang = ""; continuous = false; interimResults = false;
  onstart?: () => void; onend?: () => void; onresult?: (ev: unknown) => void; onerror?: (ev: { error: string }) => void;
  start = vi.fn(); abort = vi.fn(() => this.onend?.());
  constructor() { Fake.last = this; }
  says(...parts: string[]) { act(() => this.onresult?.({ results: parts.map((transcript) => [{ transcript }]) })); }
}
function Box() {
  const [text, setText] = useState("For Porto:");
  const speech = useSpeech(setText);
  return <><output>{text}</output><i>{speech.state}/{speech.trouble}</i>
    <button onClick={() => speech.start(text)}>go</button><button onClick={speech.stop}>stop</button><button onClick={speech.cancel}>cancel</button></>;
}
const text = () => document.querySelector("output")!.textContent;
const state = () => document.querySelector("i")!.textContent;
const press = (name: string) => act(() => screen.getByRole("button", { name }).click());

beforeEach(() => { vi.useFakeTimers(); vi.stubGlobal("webkitSpeechRecognition", Fake); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); });

test("a browser that can't has no button to show", () => {
  expect(canSpeak()).toBe(true);
  vi.unstubAllGlobals();
  expect(canSpeak()).toBe(false);
});

test("words land after what was in the box, and stopping keeps them", () => {
  render(<Box />);
  press("go");
  expect(state()).toBe("starting/");
  act(() => Fake.last.onstart?.());
  expect(state()).toBe("listening/");
  Fake.last.says("a week");
  Fake.last.says("a week", "in May");
  expect(text()).toBe("For Porto: a week in May");
  press("stop");
  expect(state()).toBe("off/");
  Fake.last.says("too late");
  expect(text()).toBe("For Porto: a week in May");
});

test("cancelling puts the box back, and silence stops it", () => {
  render(<Box />);
  press("go");
  act(() => Fake.last.onstart?.());
  Fake.last.says("wrong");
  press("cancel");
  expect(text()).toBe("For Porto:");
  press("go");
  act(() => Fake.last.onstart?.());
  Fake.last.says("right");
  act(() => { vi.advanceTimersByTime(3900); });
  expect(state()).toBe("listening/");
  act(() => { vi.advanceTimersByTime(200); });
  expect(state()).toBe("off/");
  expect(text()).toBe("For Porto: right");
});

test("it says what went wrong", () => {
  render(<Box />);
  for (const [error, why] of [["not-allowed", "refused"], ["service-not-allowed", "failed"], ["network", "failed"], ["no-speech", "silent"]]) {
    press("go");
    act(() => Fake.last.onerror?.({ error }));
    expect(state()).toBe(`off/${why}`);
  }
  press("go");
  act(() => Fake.last.onend?.()); // ended without ever starting
  expect(state()).toBe("off/failed");
});

test("phones that repeat themselves, and the language", () => {
  const heard = (...parts: string[]) => words(parts.map((transcript) => [{ transcript }]));
  expect(heard("Add", "Add a week", "Add a week in Porto")).toBe("Add a week in Porto");
  expect(heard("Add a week", " in Porto")).toBe("Add a week in Porto");
  expect(voice("en", ["fr-CA", "en-ZA"])).toBe("en-ZA");
  expect(voice("ar", ["en-ZA"])).toBe("ar-SA");
});
