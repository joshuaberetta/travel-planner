import { useState } from "react";
import { type DjangoForm, Fields, FormErrors, PlacePicker } from "@/components/Form";
import { Form, PostButton, useShared, visit } from "@/lib/router";
import { T, t } from "../../../i18n";

interface Props {
  form: DjangoForm;
  home: DjangoForm;
  has_mfa: boolean;
  apps: { name: string; disconnect_url: string }[];
  changes: { id: number; text: string; undone: boolean; how: string; ago: string }[];
  calendar: { url: string; following: boolean; bookings: boolean; settings_url: string };
  mcp_url: string;
  plan: string;
}

function CopyField({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch { /* no clipboard: the field is selected on click instead */ }
  };
  return (
    <p className="copy-row">
      <input type="text" readOnly value={value} className="copy-field" aria-label={label} onFocus={(ev) => ev.target.select()} />
      <button type="button" className="button secondary small" onClick={copy}>{copied ? t("Copied") : t("Copy")}</button>
    </p>
  );
}

export default function Profile({ form, home, has_mfa, apps, changes, calendar, mcp_url, plan }: Props) {
  const { site } = useShared();
  const setCalendar = (action: string, include?: boolean) =>
    visit(calendar.settings_url, { method: "post", data: { action, ...(include === undefined ? {} : { include: include ? "1" : "" }) }, keepScroll: true });
  return (
    <>
      <h1>{t("Profile")}</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <Fields form={form} names={["name", "colour", "overlap_radius_km", "overlap_emails", "reach_out_weeks", "home_currency"]} />
        <Fields form={form} names={["reach_out", "share_email"]} />
        <PlacePicker form={home} label={t("Home base")} />
        <div className="form-actions"><button type="submit" className="button">{t("Save")}</button></div>
      </Form>
      <p className="muted small">
        <T text="Your colour is used for your row on the timeline and your route on the map. <a>Change password</a> · <a2>Email addresses</a2>" a={<a href="/accounts/password/change/" />} a2={<a href="/accounts/email/" />} />
      </p>

      <h2>{t("Two-factor login")}</h2>
      <div className="card">
        <p>{has_mfa
          ? t("On. You need your authenticator app (or a recovery code) to sign in.")
          : t("Off. Your travel dates show when you are away from home, so turning this on is worth it.")}</p>
        <a className="button secondary" href="/accounts/2fa/">{has_mfa ? t("Manage two-factor login") : t("Turn on two-factor login")}</a>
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
          </>
        ) : (
          <>
            <p>{t("None.")}{mcp_url && ` ${t("To use your trips from your AI assistant or agent, add this address as a custom MCP connector:")}`}</p>
            {mcp_url && <CopyField value={mcp_url} label={t("Connector address")} />}
          </>
        )}
      </div>

      {changes.length > 0 && (
        <>
          <h2>{t("Recent changes")}</h2>
          <div className="card">
            <ul className="plain small">
              {changes.map((c) => (
                <li key={c.id}>
                  <span>{c.text}{c.undone && <span className="muted">{" "}{t("(undone)")}</span>}</span>
                  <span className="muted"><T text="{how}, {ago} ago" how={c.how} ago={c.ago} /></span>
                </li>
              ))}
            </ul>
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
          <button type="submit" className="button secondary small">{t("Download everything (JSON)")}</button>
        </Form>
        <p className="muted small">{t("Your stays, events, trips, bookings, money, contacts, people you know, follows, groups and change history, in one file.")}</p>
        <p><a className="danger" href="/account/delete/">{t("Delete my account")}</a></p>
      </div>
    </>
  );
}
