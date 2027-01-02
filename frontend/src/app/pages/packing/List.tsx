/* One packing list: add in one line, tick with one tap. */
import { type FormEvent, useRef, useState } from "react";
import { Icon } from "@/components/Icon";
import { type ListHead, Packed } from "@/components/PackingCard";
import { Back, PageHead } from "@/components/bits";
import { ask } from "@/lib/ask";
import { type Item, usePacking } from "@/lib/packing";
import { Form, PostButton } from "@/lib/router";
import { t } from "../../../i18n";

type Groups = [key: string, label: string][];
interface Props { list: ListHead & { rows: Item[] }; groups: Groups }

const Choice = ({ groups, ...rest }: { groups: Groups } & React.SelectHTMLAttributes<HTMLSelectElement>) => (
  <select {...rest}>{groups.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select>
);

function Row({ item, groups, ticks, send }: { item: Item; groups: Groups; ticks: boolean; send: ReturnType<typeof usePacking>["send"] }) {
  const [open, setOpen] = useState(false);
  const change = useRef<HTMLButtonElement>(null);
  const id = String(item.id);
  const close = () => { setOpen(false); requestAnimationFrame(() => change.current?.focus()); };
  const save = async (ev: FormEvent<HTMLFormElement>) => {
    ev.preventDefault();
    const data = Object.fromEntries([...new FormData(ev.currentTarget)].map(([k, v]) => [k, String(v)]));
    if (await send({ do: "edit", item: id, ...data })) close();
  };
  const named = <><bdi>{item.name}</bdi>{item.quantity !== null && <>{" "}<span className="muted pk-many">× {item.quantity}</span></>}</>;
  return (
    <li className={item.packed ? "done" : undefined}>
      <div className="pk-row">
        {ticks ? (
          <label>
            <input type="checkbox" checked={item.packed} onChange={(ev) => {
              const packed = ev.target.checked;
              void send({ do: "tick", item: id, packed: packed ? "1" : "" }, (all) => all.map((i) => (i.id === item.id ? { ...i, packed } : i)));
            }} />
            <span>{named}</span>
          </label>
        ) : <span className="pk-plain">{named}</span>}
        <button type="button" ref={change} className="pk-tool" aria-expanded={open} aria-label={t("Change {name}", { name: item.name })} title={t("Change {name}", { name: item.name })} onClick={() => setOpen(!open)}><Icon name="edit" /></button>
      </div>
      {open && (
        <form className="pk-edit" onSubmit={(ev) => { void save(ev); }} onKeyDown={(ev) => { if (ev.key === "Escape") { ev.stopPropagation(); close(); } }}>
          <label>{t("Name")}<input name="name" required maxLength={120} defaultValue={item.name} autoFocus /></label>
          <label>{t("How many")}<input name="quantity" type="number" inputMode="numeric" min={1} max={999} defaultValue={item.quantity ?? ""} /></label>
          <label>{t("Group")}<Choice name="group" groups={groups} defaultValue={item.group} /></label>
          <div className="actions">
            <button type="submit" className="button small">{t("Save")}</button>
            <button type="button" className="button secondary small" onClick={close}>{t("Cancel")}</button>
            <button type="button" className="link danger" onClick={() => { void send({ do: "remove", item: id }); }}>{t("Delete")}</button>
          </div>
        </form>
      )}
    </li>
  );
}

export default function List({ list, groups }: Props) {
  const { rows, send } = usePacking(list.url, list.rows);
  const [text, setText] = useState("");
  const [group, setGroup] = useState("clothes");
  const packed = rows.filter((i) => i.packed).length;
  const add = async (ev: FormEvent) => {
    ev.preventDefault();
    const name = text.trim();
    if (!name) return;
    setText("");  // ready for the next one
    if (!await send({ do: "add", name, group })) setText((now) => now || name);
  };
  const back = async () => {
    if (await ask(t("Untick everything on this list?"), t("Untick everything"))) void send({ do: "untick_all" }, (all) => all.map((i) => ({ ...i, packed: false })));
  };
  return (
    <div className="narrow packing">
      <Back href="/packing/">{t("Packing lists")}</Back>
      <PageHead title={<bdi>{list.name}</bdi>} />
      <p className="muted small">
        {list.template ? t("A template: start other lists from it. Nothing is ticked here.") : list.for && <a href={list.for.url}>{list.for.label !== list.name ? list.for.label : list.for.kind === "trip" ? t("Open the trip") : t("Open the stay")}</a>}
      </p>
      {!list.template && <div className="pk-progress" role="status"><Packed items={rows.length} packed={packed} /></div>}

      <form className="pk-add" onSubmit={(ev) => { void add(ev); }}>
        <input aria-label={t("Something to pack")} placeholder={t("Add something, such as Socks x3")} value={text} maxLength={125} enterKeyHint="done" autoComplete="off" onChange={(ev) => setText(ev.target.value)} />
        <Choice groups={groups} aria-label={t("Group")} value={group} onChange={(ev) => setGroup(ev.target.value)} />
        <button type="submit" className="button" aria-label={t("Add")} title={t("Add")}><Icon name="plus" /></button>
      </form>

      {groups.map(([key, label]) => {
        const here = rows.filter((i) => i.group === key);
        return here.length > 0 && (
          <section key={key} className="pk-group">
            <h2>{label}</h2>
            <ul>{here.map((i) => <Row key={i.id} item={i} groups={groups} ticks={!list.template} send={send} />)}</ul>
          </section>
        );
      })}

      <div className="pk-foot">
        {list.template
          ? <PostButton to="/packing/" data={{ start: list.code }} className="button">{t("Start a list from this")}</PostButton>
          : rows.length > 0 && (
            <>
              {packed > 0 && <button type="button" className="button secondary small" onClick={() => { void back(); }}>{t("Untick everything")}</button>}
              <PostButton to="" data={{ do: "template" }} className="button secondary small">{t("Save as a template")}</PostButton>
            </>
          )}
        <details>
          <summary>{t("Rename or delete")}</summary>
          <Form className="pk-rename">
            <input type="hidden" name="do" value="rename" />
            <label>{t("Name")}<input name="name" required maxLength={80} defaultValue={list.name} /></label>
            <button type="submit" className="button small">{t("Save")}</button>
          </Form>
          <PostButton to="" data={{ do: "delete" }} className="link danger" confirm={t("Delete “{name}” and everything on it? This can't be undone.", { name: list.name })} danger>{t("Delete this list")}</PostButton>
        </details>
      </div>
    </div>
  );
}
