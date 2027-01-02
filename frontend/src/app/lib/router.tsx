/* Moving between pages without reloading.

   Django decides what each page shows (travel/pages.py). The first page
   arrives inside the HTML; after that `visit()` asks for the next page's data
   with an X-Page header and swaps the component. Posts are ordinary form
   posts, so Django's views, redirects and messages work unchanged. Anything
   that isn't one of our pages (sign-in, a download) gets a normal page load. */
import {
  type ComponentType, type FormEvent, type FormHTMLAttributes, type ReactNode,
  createContext, useContext, useRef, useSyncExternalStore,
} from "react";
import type { PageData, Shared } from "../types";
import { language, t } from "../../i18n";
import { ask } from "./ask";

type Module = { default: ComponentType<never>; wide?: boolean };
type Loader = () => Promise<Module>;
const loaders = import.meta.glob("../pages/**/*.tsx") as Record<string, Loader>;

export interface State {
  page: PageData;
  Component: ComponentType<Record<string, unknown>>;
  /** Changes when the page should start afresh, not just get new data. */
  key: string;
  busy: boolean;
  /** On the way to another page, not saving something. */
  going?: boolean;
  /** Goes up with each message raised in the browser, so it is shown at once. */
  notes?: number;
  /** The page wants the full width (maps, timelines): it exports `wide`. */
  wide: boolean;
}

export interface VisitOptions {
  method?: "get" | "post";
  data?: FormData | Record<string, string | number | boolean | null | undefined>;
  /** Replace this entry in the browser's history instead of adding one. */
  replace?: boolean;
  /** Stay where the page is scrolled (filters, small actions). */
  keepScroll?: boolean;
}

let state: State;
let request: AbortController | null = null;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());
const set = (next: Partial<State>) => { state = { ...state, ...next }; emit(); };

/** What a script outside the app gives (PageData.module). */
export interface Outside { page: (name: string) => Module | undefined; words: (language: string) => Promise<void> }

export async function resolve({ component: name, module: from }: Pick<PageData, "component" | "module">) {
  if (from) {
    const outside = (await import(/* @vite-ignore */ from)) as Outside;
    const found = outside.page(name);
    if (!found) throw new Error(`No page called ${name}`);
    await outside.words(language());
    return { Component: found.default as unknown as State["Component"], wide: !!found.wide };
  }
  const load = loaders[`../pages/${name}.tsx`];
  if (!load) throw new Error(`No page called ${name}`);
  const module = await load();
  return { Component: module.default as unknown as State["Component"], wide: !!module.wide };
}

const keyFor = (page: PageData) => `${page.component} ${new URL(page.url, location.origin).pathname}`;

export async function start(page: PageData) {
  state = { page, ...(await resolve(page)), key: keyFor(page), busy: false };
  history.replaceState({ scroll: 0, ...history.state }, "", location.href);
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";
  addEventListener("popstate", (ev) => {
    if (closeTop) { const close = closeTop; closeTop = null; return close(); }
    void visit(location.href, {}, { scroll: (ev.state?.scroll as number) ?? 0 });
  });
  document.addEventListener("click", onClick);
  return state;
}

/** Something large over the page, which the browser's Back closes, leaving the page
    as it is. Gives what closes it, and what to call when it is gone. */
let closeTop: (() => void) | null = null;
export function overlay(close: () => void): [leave: () => void, drop: () => void] {
  history.replaceState({ ...history.state, scroll: scrollY }, "");
  history.pushState({ ...history.state }, "", location.href);
  closeTop = close;
  return [() => { if (closeTop === close) history.back(); }, () => { if (closeTop === close) closeTop = null; }];
}

/* Every link to a page of ours goes through the router, wherever it is
   drawn. Links marked data-native, downloads and new tabs are left alone. */
function onClick(ev: MouseEvent) {
  if (ev.defaultPrevented || ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
  const a = (ev.target as Element).closest?.("a[href]") as HTMLAnchorElement | null;
  if (!a) return openRow(ev.target as Element);
  if (!a || a.target || a.hasAttribute("download") || a.dataset.native !== undefined) return;
  if (a.origin !== location.origin || NATIVE.test(a.pathname)) return;
  if (a.pathname === location.pathname && a.search === location.search && a.hash) return; // a jump within the page
  ev.preventDefault();
  void visit(a.href);
}
/* A card or a row with data-opens opens that page from anywhere on it, except
   its own links, buttons, boxes to tick and folds, and while text is being
   selected. Its title stays a link, for the keyboard and screen readers. */
function openRow(target: Element) {
  const row = target.closest?.<HTMLElement>("[data-opens]");
  const own = target.closest?.("button, input, select, textarea, label, details, dialog, [role=button], [data-opens]");
  if (row && own === row && !getSelection()?.toString()) void visit(row.dataset.opens!);
}
/* Pages Django renders itself, and files. */
const NATIVE = /^\/(accounts|admin|o|static|calendar|mcp)\b|\.(ics|json)$/;

function body(data: VisitOptions["data"]) {
  if (!data || data instanceof FormData) return data ?? new FormData();
  const form = new FormData();
  for (const [k, v] of Object.entries(data)) if (v !== null && v !== undefined) form.append(k, String(v));
  return form;
}

/** `back` is set when the browser's Back or Forward button brought us here: the
    address has already changed, and the page goes back to where it was scrolled. */
export async function visit(href: string, options: VisitOptions = {}, back?: { scroll: number }): Promise<void> {
  const url = new URL(href, location.href);
  const method = options.method ?? "get";
  request?.abort();
  const mine = (request = new AbortController());
  if (!back) history.replaceState({ ...history.state, scroll: scrollY }, "");
  set({ busy: true, going: method === "get" && !options.keepScroll });
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      body: method === "post" ? body(options.data) : undefined,
      headers: { "X-Page": "1", "X-CSRFToken": state.page.shared.csrf, Accept: "application/json" },
      credentials: "same-origin",
      signal: mine.signal,
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") return;
    set({ busy: false, going: false });
    notify(t("Couldn't reach the server. Check your connection and try again."));
    return;
  }
  if (mine !== request) return;
  if (!response.headers.get("X-Page")) {
    // Not one of our pages: sign-in, an error page, a file. Let the browser show it.
    if (method === "get" || response.redirected) { location.assign(response.url); return; }
    set({ busy: false, going: false });
    notify(response.status === 403
      ? t("That didn't go through. Reload the page and try again.")
      : t("Something went wrong on our side. It has been logged."));
    return;
  }
  const page = (await response.json()) as PageData;
  // A new release, or another language (chosen in another tab): start afresh.
  const stale = page.version !== state.page.version || page.shared.language !== state.page.shared.language;
  if (stale && method === "get") { location.assign(response.url); return; }
  const found = await resolve(page);
  if (mine !== request) return;
  const target = new URL(response.url);
  target.hash = url.hash;
  const same = target.pathname === location.pathname && target.search === location.search;
  if (back) { /* the browser has already moved */ }
  else if (options.replace || same) history.replaceState({ scroll: options.keepScroll ? scrollY : 0 }, "", target);
  else history.pushState({ scroll: 0 }, "", target);
  state = { page, ...found, key: keyFor(page), busy: false, going: false };
  emit();
  document.title = page.title ? `${page.title} · ${page.shared.site.name}` : page.shared.site.name;
  requestAnimationFrame(() => {
    if (back) scrollTo_(back.scroll);
    else if (target.hash) toPart(target.hash);
    else if (!options.keepScroll) { scrollTo_(0); announce(page.title); }
  });
}
/** To the part of the page that an address names after its #. */
export const toPart = (hash: string) => { if (hash.length > 1) document.getElementById(hash.slice(1))?.scrollIntoView(); };
const scrollTo_ = (y: number) => window.scrollTo({ top: y, behavior: "instant" });

/** Fetch this page's data again (after something changed elsewhere). */
export const reload = () => visit(location.href, { replace: true, keepScroll: true });

/* Messages raised in the browser, shown with the server's. */
let notes: Shared["messages"] = [];
export function notify(text: string, level = "error") {
  notes = [...notes, { level, text }];
  set({ notes: (state?.notes ?? 0) + 1 });
}
/** What failed before has worked now: take the error away. */
export const nowWorks = () => notify("", "clear");
export const takeNotes = () => { const n = notes; notes = []; return n; };

/* Tell screen readers a new page is showing, and move focus to it. */
function announce(title: string) {
  const live = document.getElementById("route-status");
  if (live) live.textContent = title;
  const main = document.getElementById("main");
  if (main && !main.contains(document.activeElement)) main.focus({ preventScroll: true });
}

const subscribe = (l: () => void) => { listeners.add(l); return () => listeners.delete(l); };
export const useRouter = () => useSyncExternalStore(subscribe, () => state);

const SharedContext = createContext<Shared | null>(null);
export const SharedProvider = SharedContext.Provider;
export function useShared(): Shared {
  const shared = useContext(SharedContext);
  if (!shared) throw new Error("useShared outside the app");
  return shared;
}

type FormProps = Omit<FormHTMLAttributes<HTMLFormElement>, "method" | "onSubmit"> & {
  action?: string;
  method?: "get" | "post";
  /** Post without the router: for sign-out and other places Django redirects away. */
  native?: boolean;
  /** Empty the form once it is sent: a box that adds something, so a second press doesn't add it twice. */
  clear?: boolean;
  keepScroll?: boolean;
  children: ReactNode;
};

/** A form that posts through the router. Fields are ordinary inputs with names. */
export function Form({ action, method = "post", native, keepScroll, clear, children, ...rest }: FormProps) {
  const shared = useShared();
  const sending = useRef(false);
  const onSubmit = (ev: FormEvent<HTMLFormElement>) => {
    if (native) return;
    ev.preventDefault();
    if (sending.current) return; // pressed again while the first is on its way
    const submitter = (ev.nativeEvent as SubmitEvent).submitter;
    const data = new FormData(ev.currentTarget, submitter);
    const to = submitter?.getAttribute("formaction") || action || location.href;
    if (method === "get") {
      const target = new URL(to, location.href);
      target.search = "";
      for (const [k, v] of data) if (typeof v === "string" && v) target.searchParams.append(k, v);
      void visit(target.href, { keepScroll, replace: keepScroll });
    } else {
      const form = ev.currentTarget;
      const button = submitter ?? form.querySelector<HTMLElement>("button[type=submit]");
      sending.current = true;
      // Shown by the style (.button[data-busy]), so the words React drew stay its own.
      button?.setAttribute("data-busy", form.classList.contains("form") && !button.classList.contains("danger") ? t("Saving…") : "");
      button?.setAttribute("aria-disabled", "true");
      void visit(to, { method: "post", data, keepScroll }).then(() => { if (clear) form.reset(); }).finally(() => {
        sending.current = false;
        button?.removeAttribute("data-busy");
        button?.removeAttribute("aria-disabled");
      });
    }
  };
  return (
    <form action={action} method={method} onSubmit={onSubmit} {...rest}>
      {native && method === "post" && <input type="hidden" name="csrfmiddlewaretoken" value={shared.csrf} />}
      {children}
    </form>
  );
}

/** A button that posts one small action ("Done", "Approve"). With `confirm` it
    asks first; the dialog's button says what this one says, unless `act` does. */
export function PostButton({ to, data, confirm: question, act, danger, keepScroll = true, children, ...rest }: {
  to: string; data?: Record<string, string | number>; confirm?: string; keepScroll?: boolean; children: ReactNode;
  /** The words on the dialog's button, where this one is only a picture. */
  act?: string;
  /** It takes something away. A button styled as danger is one already. */
  danger?: boolean;
} & Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, "onClick" | "type">) {
  const press = async (button: HTMLButtonElement) => {
    const words = act ?? button.textContent.trim();
    if (question && !(await ask(question, words, danger ?? /\bdanger\b/.test(rest.className ?? "")))) return;
    void visit(to, { method: "post", data, keepScroll });
  };
  return <button type="button" {...rest} onClick={(ev) => { void press(ev.currentTarget); }}>{children}</button>;
}
