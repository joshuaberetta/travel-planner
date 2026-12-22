import { useState } from "react";
import { type DjangoForm, Fields, FormErrors, PlacePicker } from "@/components/Form";
import { Form, PostButton, useShared, visit } from "@/lib/router";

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
      <button type="button" className="button secondary small" onClick={copy}>{copied ? "Copied" : "Copy"}</button>
    </p>
  );
}

export default function Profile({ form, home, has_mfa, apps, changes, calendar, mcp_url, plan }: Props) {
  const { site } = useShared();
  const setCalendar = (action: string, include?: boolean) =>
    visit(calendar.settings_url, { method: "post", data: { action, ...(include === undefined ? {} : { include: include ? "1" : "" }) }, keepScroll: true });
  return (
    <>
      <h1>Profile</h1>
      <Form className="card form">
        <FormErrors form={form} />
        <Fields form={form} names={["name", "colour", "overlap_radius_km", "overlap_emails", "reach_out_weeks", "home_currency"]} />
        <Fields form={form} names={["reach_out", "share_email"]} />
        <PlacePicker form={home} label="Home base" />
        <div className="form-actions"><button type="submit" className="button">Save</button></div>
      </Form>
      <p className="muted small">
        Your colour is used for your row on the timeline and your route on the map.{" "}
        <a href="/accounts/password/change/">Change password</a> · <a href="/accounts/email/">Email addresses</a>
      </p>

      <h2>Two-factor login</h2>
      <div className="card">
        <p>{has_mfa
          ? "On. You need your authenticator app (or a recovery code) to sign in."
          : "Off. Your travel dates show when you are away from home, so turning this on is worth it."}</p>
        <a className="button secondary" href="/accounts/2fa/">{has_mfa ? "Manage" : "Turn on"} two-factor login</a>
      </div>

      <h2 id="calendar">Calendar feed</h2>
      <div className="card">
        {calendar.url ? (
          <>
            <p>Add this link to Google Calendar (“From URL”), Apple Calendar or Outlook (“Subscribe”). Calendars refresh it every few hours.</p>
            <CopyField value={calendar.url} label="Calendar link" />
            <p className="muted small">
              Anyone with the link can see what's in the feed: your stays and events (never notes)
              {calendar.bookings && ", your bookings with their references"}
              {calendar.following && ", and stays of people you follow as they share them with you"}.
              Reset the link if it gets out.
            </p>
            <p><label className="check">
              <input type="checkbox" checked={calendar.following} onChange={(ev) => setCalendar("following", ev.target.checked)} /> Include people I follow
            </label></p>
            <p><label className="check">
              <input type="checkbox" checked={calendar.bookings} onChange={(ev) => setCalendar("bookings", ev.target.checked)} /> Include my bookings{" "}
              <span className="muted small">(flight and train times, check-in and check-out, with references)</span>
            </label></p>
            <div className="form-actions">
              <PostButton to={calendar.settings_url} data={{ action: "reset" }} className="button secondary"
                confirm="Make a new link? Calendars using the old one stop updating.">Reset link</PostButton>
              <PostButton to={calendar.settings_url} data={{ action: "off" }} className="button secondary">Turn off</PostButton>
            </div>
          </>
        ) : (
          <>
            <p>Off. Turn it on to see your trips in your own calendar app, through a private link.</p>
            <PostButton to={calendar.settings_url} data={{ action: "on" }} className="button">Turn on</PostButton>
          </>
        )}
      </div>

      <h2>Connected apps</h2>
      <div className="card">
        {apps.length ? (
          <>
            <p>These assistants can read your trips (and what people share with you) as you.</p>
            <ul className="plain">
              {apps.map((app) => (
                <li key={app.disconnect_url}>
                  <strong>{app.name}</strong>
                  <PostButton to={app.disconnect_url} className="button small danger" confirm={`Disconnect ${app.name}?`}>Disconnect</PostButton>
                </li>
              ))}
            </ul>
          </>
        ) : (
          <>
            <p>None.{mcp_url && " To use your trips from your AI assistant or agent, add this address as a custom MCP connector:"}</p>
            {mcp_url && <CopyField value={mcp_url} label="Connector address" />}
          </>
        )}
      </div>

      {changes.length > 0 && (
        <>
          <h2>Recent changes</h2>
          <div className="card">
            <ul className="plain small">
              {changes.map((c) => (
                <li key={c.id}>
                  <span>{c.text}{c.undone && <span className="muted"> (undone)</span>}</span>
                  <span className="muted">{c.how}, {c.ago} ago</span>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}

      {site.billing && (
        <>
          <h2>Plan</h2>
          <div className="card"><p><strong>{plan}.</strong> <a href="/billing/">Your plan and billing</a></p></div>
        </>
      )}

      <h2>Your data</h2>
      <div className="card">
        <Form action="/account/export/" native className="inline-form">
          <button type="submit" className="button secondary small">Download everything (JSON)</button>
        </Form>
        <p className="muted small">Your stays, events, trips, bookings, money, contacts, people you know, follows, groups and change history, in one file.</p>
        <p><a className="danger" href="/account/delete/">Delete my account</a></p>
      </div>
    </>
  );
}
