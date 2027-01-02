/* Sharing: groups of followers, how much unconfirmed plans show, and a
   preview of your plans as one follower sees them. */
import { Back, type LinkRef, type PersonRef } from "@/components/bits";
import { PeopleField } from "@/components/PeopleField";
import { Form, PostButton, visit } from "@/lib/router";
import { msg, t, T } from "../../../i18n";

interface PreviewRow {
  stay: LinkRef & { start: string }; level: string | null; level_label: string; shown: string; full: boolean; events: string[];
}
interface Props {
  groups: { id: number; name: string; members: number[] }[];
  followers: { id: number; person: PersonRef; level: string }[];
  rough_levels: [string, string][];
  rough_level: string;
  preview: { id: number; name: string; rows: PreviewRow[] } | null;
  people_url: string;
}

const LEVELS: [string, string][] = [
  [msg("Hidden"), msg("Not shown at all. Only as a group level on one item.")],
  [msg("Busy"), msg("That you're away on those dates; not where.")],
  [msg("Location"), msg("City and dates, and whether it's confirmed.")],
  [msg("Details"), msg("Also titles, events and who you're with.")],
  [msg("Full"), msg("Also your notes and bookings (times and references, never what they cost). For a partner or travel companion.")],
];

export default function Sharing({ groups, followers, rough_levels, rough_level, preview, people_url }: Props) {
  return (
    <>
      <Back href={people_url}>{t("People")}</Back>
      <h1>{t("Sharing")}</h1>
      <p className="muted">
        <T text={"Who sees how much of your plans. Each follower has their own level (set on the <a>People</a> page), from Busy to Full. Groups let you change that for one stay, event or trip: \"Family sees this one as Busy only\", or \"my partner sees this trip in full\". New stays stay private until you mark them for followers. One set to \"Only the people on it\" is seen only by the people on it who follow you."} a={<a href={people_url} />} />
      </p>

      <section className="card">
        <h2>{t("Levels")}</h2>
        <dl className="levels">
          {LEVELS.map(([name, what]) => <div key={name} style={{ display: "contents" }}><dt>{t(name)}</dt><dd>{t(what)}</dd></div>)}
        </dl>
      </section>

      <section className="card">
        <h2>{t("Groups")}</h2>
        {followers.length === 0 && <p className="muted">{t("Nobody follows you yet. Groups are made of your followers.")}</p>}
        {groups.map((g) => (
          <div className="group" key={g.id}>
            <Form className="inline-form" keepScroll>
              <input type="hidden" name="action" value="rename" /><input type="hidden" name="group" value={g.id} />
              <input type="text" name="name" defaultValue={g.name} maxLength={60} aria-label={t("Group name")} required />
              <button type="submit" className="button secondary small">{t("Rename")}</button>
              <PostButton to={location.pathname} data={{ action: "delete", group: g.id }} className="link danger"
                confirm={t("Delete “{name}”? Levels set for it on stays and trips go too.", { name: g.name })}>{t("Delete")}</PostButton>
            </Form>
            {followers.length > 0 && (
              <Form className="members" keepScroll key={g.members.join()}>
                <input type="hidden" name="action" value="members" /><input type="hidden" name="group" value={g.id} />
                <PeopleField legend={<span className="sr">{t("Members of {name}", { name: g.name })}</span>} name="members" value={g.members.map(String)} choices={followers.map((f) => [String(f.id), f.person.name])} />
                <button type="submit" className="button small">{t("Save members")}</button>
              </Form>
            )}
          </div>
        ))}
        {groups.length === 0 && (
          <p className="muted">{t("No groups yet. Make one, such as \"Family\" or \"Close friends\", then set its level on any stay, event or trip from that item's form.")}</p>
        )}
        <Form className="inline-form" keepScroll key={groups.length}>
          <input type="hidden" name="action" value="create" />
          <input type="text" name="name" maxLength={60} placeholder={t("New group, e.g. Family")} aria-label={t("New group name")} required />
          <button type="submit" className="button small">{t("Add group")}</button>
        </Form>
      </section>

      <section className="card">
        <h2>{t("Tentative stays and ideas")}</h2>
        <Form className="inline-form" keepScroll>
          <input type="hidden" name="action" value="rough" />
          <select name="rough_level" aria-label={t("Unconfirmed stays show at most")} defaultValue={rough_level}>
            {rough_levels.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
          </select>
          <button type="submit" className="button small">{t("Save")}</button>
        </Form>
        <p className="muted small">{t("Plans that aren't fixed yet can show less: \"At most Busy\" means followers only see that you might be away. A group level set on the stay or its trip still applies.")}</p>
      </section>

      <section className="card" id="preview">
        <h2>{t("See it as a follower")}</h2>
        {followers.length ? (
          <>
            <div className="inline-form">
              <select aria-label={t("Follower")} value={preview?.id ?? ""}
                onChange={(ev) => void visit(ev.target.value ? `?as=${ev.target.value}` : location.pathname, { keepScroll: true, replace: true })}>
                <option value="">{t("Pick someone…")}</option>
                {followers.map((f) => <option key={f.id} value={f.id}>{f.person.name} ({f.level})</option>)}
              </select>
            </div>
            {preview && (
              <>
                <p className="muted small"><T text="Your stays from today, as {name} sees them." name={preview.name} /></p>
                <div className="table-wrap">
                  <table className="table">
                    <thead><tr><th>{t("Your stay")}</th><th>{t("When")}</th><th>{t("They see")}</th></tr></thead>
                    <tbody>
                      {preview.rows.map((row) => (
                        <tr key={row.stay.url}>
                          <td><a href={row.stay.url}>{row.stay.label}</a></td>
                          <td className="nowrap">{row.stay.start}</td>
                          <td>
                            {row.level ? (
                              <>
                                <span className={`pill level-${row.level}`}>{row.level_label}</span> {row.shown}
                                {row.full && <span className="muted small">{" "}{t("with notes and bookings")}</span>}
                                {row.events.length > 0 && <div className="muted small"><T text="Events: {value}" value={row.events.join(", ")} /></div>}
                              </>
                            ) : <span className="muted">{t("Nothing")}</span>}
                          </td>
                        </tr>
                      ))}
                      {preview.rows.length === 0 && <tr><td colSpan={3} className="muted">{t("No upcoming stays.")}</td></tr>}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </>
        ) : <p className="muted">{t("Nobody follows you yet.")}</p>}
      </section>
    </>
  );
}
