/* The user's own tags on their adventures: give one another name, or take it
   off every adventure at once. The adventures themselves stay. */
import { Back, Empty, PageHead } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { t, tn } from "../../../i18n";
import "../../../styles/bucket.css";

interface Tag { name: string; count: number; url: string }

export default function Tags({ tags, urls }: { tags: Tag[]; urls: { list: string } }) {
  return (
    <div className="narrow bucket">
      <Back href={urls.list}>{t("Adventures")}</Back>
      <PageHead title={t("Tags")} />
      <p className="lede">{t("Your own words for sorting your adventures. Only you see them. Give one another name and it changes on every adventure that has it; use a name that is already there and the two become one.")}</p>
      {tags.length === 0
        ? <Empty>{t("No tags yet. Add one on an adventure's page, or when you add an adventure.")}</Empty>
        : (
          <ul className="bl-taglist">
            {tags.map((tag) => (
              <li key={tag.name} className="card">
                <p className="bl-tagname"><a href={tag.url}>{tag.name}</a> <span className="muted small">{tn("{n} adventure", "{n} adventures", tag.count)}</span></p>
                <Form className="bl-addtag">
                  <input type="hidden" name="do" value="rename" />
                  <input type="hidden" name="tag" value={tag.name} />
                  <input name="name" defaultValue={tag.name} maxLength={30} required aria-label={t("New name for {tag}", { tag: tag.name })} />
                  <button type="submit" className="button secondary small">{t("Rename")}</button>
                  <PostButton to="" data={{ do: "delete", tag: tag.name }} className="link danger"
                    confirm={tn("Take “{tag}” off {n} adventure? The adventure stays.", "Take “{tag}” off {n} adventures? The adventures stay.", tag.count, { tag: tag.name })}>
                    {t("Delete tag")}
                  </PostButton>
                </Form>
              </li>
            ))}
          </ul>
        )}
    </div>
  );
}
