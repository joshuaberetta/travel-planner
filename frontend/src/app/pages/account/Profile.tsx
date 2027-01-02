import { useState } from "react";
import { Pager, type PagerData } from "@/components/Pager";
import { type DjangoForm, Fields, FormErrors, PlacePicker } from "@/components/Form";
import { Form, PostButton, useShared, visit } from "@/lib/router";
import { ConnectSteps } from "@/components/Connect";
import { CopyField } from "@/components/CopyField";
import { Device, type PushState } from "@/components/Device";
import { T, t } from "../../../i18n";

interface Props {
  form: DjangoForm;
  home: DjangoForm;
  has_mfa: boolean;
  apps: { name: string; disconnect_url: string }[];
  changes: { id: number; text: string; undone: boolean; undo: string; how: string; ago: string; by?: string }[];
  changes_pager: PagerData | null;
  calendar: { url: string; following: boolean; bookings: boolean; settings_url: string };
  mcp_url: string;
  push: PushState | null;
  /** Whether the app's notices also come as messages from Vee; null where there is no assistant. */
  vee: { on: boolean; url: string } | null;
  plan: string;
  menu: { key: string; label: string; about: string; on: boolean; home: boolean; plus: boolean }[];
  boards_url: string;
  /** What else the download holds, of what this person can open. */
  kept_too: string;
}

const MORE = ["overlap_radius_km", "overlap_emails", "reach_out_weeks", "getting_started_emails", "home_currency", "receipt_images", "reach_out", "share_email"];

export default function Profile({ form, home, has_mfa, apps, changes, changes_pager, calendar, mcp_url, plan, push, vee, menu, boards_url, kept_too }: Props) {
  const { site } = useShared();
  const [wide] = useState(() => !matchMedia("(max-width: 760px)").matches);
  const setCalendar = (action: string, include?: boolean) =>
    visit(calendar.settings_url, { method: "post", data: { action, ...(include === undefined ? {} : { include: include ? "1" : "" }) }, keepScroll: true });
  return (
    <>
      <h1>{t("Profile")}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <Fields form={form} names={["name", "colour"]} />
        <PlacePicker form={home} label={t("Home base")} />
        {/* A phone shows the first three alone. What is wrong is never folded away. */}
        <details className="more-settings" open={wide || MORE.some((n) => form.fields[n]?.errors.length)}
          onInvalidCapture={(ev) => { ev.currentTarget.open = true; }}>
          <summary>{t("More settings")}</summary>
          <Fields form={form} names={MORE.slice(0, -2)} />
          <Fields form={form} names={MORE.slice(-2)} />
        </details>
        <div className="form-actions"><button type="submit" className="button">{t("Save")}</button></div>
      </Form>

      <h2 id="sign-in">{t("Sign-in and password")}</h2>
      <div className="card">
        <div className="form-actions">
          <a className="button secondary" href="/accounts/password/change/">{t("Change password")}</a>
          <a className="button secondary" href="/accounts/email/">{t("Email addresses")}</a>
        </div>
        <h3>{t("Two-factor login")}</h3>
        <p>{has_mfa
          ? t("On. You need your authenticator app (or a recovery code) to sign in.")
          : t("Off. Your travel dates show when you are away from home, so turning this on is worth it.")}</p>
        <a className="button secondary" href="/accounts/2fa/">{has_mfa ? t("Manage two-factor login") : t("Turn on two-factor login")}</a>
      </div>

      <h2 id="menu">{t("More for your menu")}</h2>
      <div className="card">
        <p>{t("Turn on what you want in your menu. Turning something off only takes it out of there: what you saved stays, and links to it still open.")} {t("With both Adventures and Starred places on, the two share one entry, Ideas.")}</p>
        <ul className="plain">
          {menu.map((f) => (
            <li key={f.key}>
              <label className="check">
                <input type="checkbox" role="switch" checked={f.on} onChange={(ev) => visit("/profile/menu/", { method: "post", data: { key: f.key, on: ev.target.checked ? "1" : "" }, keepScroll: true })} />{" "}
                <strong>{f.label}</strong> <span className="muted small" style={{ display: "block", paddingInlineStart: "1.6rem" }}>{f.about}{f.home && ` ${t("Also shown on Home.")}`}{f.plus && ` ${t("Part of Plus.")}`}</span>
              </label>
            </li>
          ))}
        </ul>
      </div>

      <h2 id="calendar">{t("Calendar feed")}</h2>
      <div className="card">
        {calendar.url ? (
          <>
            <p>{t("Add this link to Google Calendar (“From URL”), Apple Calendar or Outlook (“Subscribe”). Calendars refresh it every few hours.")}</p>
            <CopyField value={calendar.url} label={t("Calendar link")} />
            <p className="muted small">
              {t("Anyone with the link can see what's in the feed: your stays and events (never notes).")}
              {calendar.bookings && ` ${t("Also your bookings with their references.")}`}
              {calendar.following && ` ${t("Also stays of people you follow, as they share them with you.")}`}{" "}{t("Reset the link if it gets out.")}
            </p>
            <p><label className="check">
              <input type="checkbox" checked={calendar.following} onChange={(ev) => setCalendar("following", ev.target.checked)} />{" "}{t("Include people I follow")}
            </label></p>
            <p><label className="check">
              <input type="checkbox" checked={calendar.bookings} onChange={(ev) => setCalendar("bookings", ev.target.checked)} />{" "}<T text="Include my bookings <span>(flight and train times, check-in and check-out, with references)</span>" span={<span className="muted small" />} />
            </label></p>
            <div className="form-actions">
              <PostButton to={calendar.settings_url} data={{ action: "reset" }} className="button secondary"
                confirm={t("Make a new link? Calendars using the old one stop updating.")}>{t("Reset link")}</PostButton>
              <PostButton to={calendar.settings_url} data={{ action: "off" }} className="button secondary">{t("Turn off")}</PostButton>
            </div>
          </>
        ) : (
          <>
            <p>{t("Off. Turn it on to see your trips in your own calendar app, through a private link.")}</p>
            <PostButton to={calendar.settings_url} data={{ action: "on" }} className="button">{t("Turn on")}</PostButton>
          </>
        )}
      </div>

      <h2>{t("Connected apps")}</h2>
      <div className="card">
        {apps.length ? (
          <>
            <p>{t("These assistants can read your trips (and what people share with you) as you.")}</p>
            <ul className="plain">
              {apps.map((app) => (
                <li key={app.disconnect_url}>
                  <strong>{app.name}</strong>
                  <PostButton to={app.disconnect_url} className="button small danger" confirm={t("Disconnect {name}?", { name: app.name })}>{t("Disconnect")}</PostButton>
                </li>
              ))}
            </ul>
            {mcp_url && <details className="fold"><summary>{t("Connect another assistant")}</summary><ConnectSteps address={mcp_url} /></details>}
          </>
        ) : (
          <>
            <p>{mcp_url ? t("None yet. Connect your AI assistant and it can read and change your plans as you ask it to.") : t("None.")}</p>
            {mcp_url && <ConnectSteps address={mcp_url} />}
          </>
        )}
        {boards_url && <p className="small"><T text="<a>Handoff boards</a> let your assistant and an outside agent, such as a booking concierge, pass tasks to each other." a={<a href={boards_url} />} /></p>}
      </div>

      <h2 id="phone">{t("On your phone")}</h2>
      <Device push={push} />

      {vee && (
        <>
          <h2 id="vee">Vee</h2>
          <div className="card">
            <p><label className="check">
              <input type="checkbox" checked={vee.on} onChange={(ev) => visit(vee.url, { method: "post", data: { on: ev.target.checked ? "1" : "" }, keepScroll: true })} />{" "}{t("Vee writes to me here")}
            </label></p>
            <p className="muted small">{t("Reminders, overlaps and news from your group trips also arrive as messages from Vee in the app, three a day at most. No extra emails.")}</p>
          </div>
        </>
      )}

      {changes.length > 0 && (
        <>
          <h2 id="changes">{t("Recent changes")}</h2>
          <div className="card">
            <ul className="plain small">
              {changes.map((c) => (
                <li key={c.id}>
                  <span>{c.by && <><strong><bdi>{c.by}</bdi></strong>{": "}</>}{c.text}{c.undone && <span className="muted">{" "}{t("(undone)")}</span>}</span>
                  <span className="muted"><T text="{how}, {ago} ago" how={c.how} ago={c.ago} />{c.undo && <>{" · "}<PostButton to={c.undo} className="link" confirm={t("Undo this? {what}", { what: c.text })}>{t("Undo")}</PostButton></>}</span>
                </li>
              ))}
            </ul>
            <Pager pager={changes_pager} label={t("Recent changes")} />
          </div>
        </>
      )}

      {site.billing && (
        <>
          <h2>{t("Plan")}</h2>
          <div className="card"><p><strong>{plan}.</strong> <a href="/billing/">{t("Your plan and billing")}</a></p></div>
        </>
      )}

      <h2>{t("Your data")}</h2>
      <div className="card">
        <Form action="/account/export/" native className="inline-form">
          <button type="submit" className="button secondary small">{t("Download everything")}</button>
        </Form>
        <p className="muted small">{t("Your stays, events, trips, bookings, money, contacts, people you know, follows, groups, boards, starred lists, packing lists, conversations with the assistant and change history, in one file.")}{kept_too && <>{" "}{t("Also, if you keep them here: {things}.", { things: kept_too })}</>}</p>
        <p><a className="danger" href="/account/delete/">{t("Delete my account")}</a></p>
      </div>
    </>
  );
}
