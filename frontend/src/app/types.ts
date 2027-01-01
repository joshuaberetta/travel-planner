/* What Django sends with every page (travel/pages.py). */

export interface NavItem {
  key: string;
  label: string;
  icon: string;
  url: string;
  active: boolean;
  exact: boolean;
  count: number;
  count_title: string;
  /** The first of a group of sections in the menu. */
  starts: boolean;
}

export interface Shared {
  /** A code from src/i18n LANGUAGES. */
  language: string;
  site: { name: string; contact_email: string; signup_open: boolean; billing: boolean; agent: boolean };
  csrf: string;
  messages: { level: string; text: string }[];
  user: { name: string; colour: string; person: number; staff: boolean; office: boolean; has_money: boolean; plan: "free" | "plus" | "max"; assistant: boolean; adds_with_vee: boolean; voice: boolean; currencies: string[]; push_key: string } | null;
  /** What this page is about, when the assistant can be asked about it. */
  about?: { kind: string; id: number; label: string } | null;
  nav: { items: NavItem[]; tabs: { label: string; url: string; current: boolean; mark?: boolean }[]; /** The current tab's own views: a second row. */ views?: { label: string; url: string; current: boolean }[]; page: string } | null;
}

export interface PageData<P = Record<string, unknown>> {
  component: string;
  /** The script that holds the component, when the app itself doesn't. */
  module?: string;
  props: P;
  title: string;
  url: string;
  version: string;
  shared: Shared;
}

/* A Django form, described for the browser (travel/forms_json.py). */
export interface FieldData {
  name: string;
  /** The name posted, with the form's prefix. */
  html_name: string;
  label: string;
  help: string;
  type:
    | "text" | "textarea" | "number" | "date" | "datetime" | "time" | "email" | "url" | "password"
    | "checkbox" | "select" | "multiselect" | "checkboxes" | "radio" | "colour" | "hidden";
  required: boolean;
  value: string | string[] | boolean | null;
  choices?: [string, string][];
  /** A text field better filled by picking: `choices` are what to pick from. */
  picker?: "countries" | "currency" | "people";
  errors: string[];
  attrs: Record<string, string | number | boolean>;
}

export interface FormData_ {
  fields: Record<string, FieldData>;
  order: string[];
  errors: string[];
  prefix: string;
}

export interface Place {
  name: string;
  city: string;
  country: string;
  lat: number;
  lng: number;
}

export type Category = "work" | "personal" | "joint" | "hidden";
export type Status = "confirmed" | "tentative" | "idea";

export interface FeedPerson { id: number; name: string; colour: string; is_me?: boolean }

export interface FeedStay {
  id: number;
  person: number;
  level: string;
  start: string;
  end: string;
  end_exclusive: string;
  date_precision: "exact" | "about" | "month";
  dates_label: string;
  title: string;
  place: Place | null;
  category: Category;
  status: Status | null;
  url: string | null;
  editable: boolean;
  overlap: boolean;
  /** Who else is on it, from Details level up. */
  companions?: { id: number; name: string }[];
  /** On a companion's copy of a joint stay: the id of the stay itself. */
  joint_of?: number;
}

export interface FeedEvent {
  id: number;
  person: number;
  stay: number | null;
  title: string;
  place: Place | null;
  start: string;
  end: string;
  end_exclusive: string;
  date_precision: string;
  dates_label: string;
  category: Category;
  status: Status;
  url: string | null;
  /** A booking at its own time, not an event of a stay. */
  booking?: boolean;
  /** Checking in or out, picking up or returning. */
  handover?: boolean;
}

export interface Feed { people: FeedPerson[]; stays: FeedStay[]; events: FeedEvent[] }
