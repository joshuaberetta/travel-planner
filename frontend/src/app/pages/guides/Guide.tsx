/* The guide for one stay: the chapter on its place and season, shared by
   everyone going there then. */
import { useEffect } from "react";
import { Back, Prose } from "@/components/bits";
import { LogoMark } from "@/components/LogoMark";
import { Form, reload } from "@/lib/router";
import { t } from "../../../i18n";

interface Chapter {
  city: string; country: string; season: string; language: string;
  sections: { key: string; title: string; text: string; /** No source backs it up. */ general: boolean }[];
  phrases: { phrase: string; meaning: string; say: string }[]; phrase_language: string;
  sources: { title: string; url: string }[]; checked: string; stale: boolean;
}
interface Props {
  guide: Chapter | null; possible: boolean; place?: string; season?: string; other_language?: boolean;
  working: boolean; blocked: string; failed: string;
  stay: { label: string; url: string };
  urls: { self: string; shelf: string; pricing: string };
}

export default function Guide({ guide, possible, place, season, other_language, working, blocked, failed, stay, urls }: Props) {
  // While it is being written, look again every few seconds.
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(() => { void reload(); }, 4000);
    return () => clearInterval(timer);
  }, [working]);

  const ask = (label: string) => (
    blocked ? <p className="muted">{blocked} <a href={urls.pricing}>{t("See the plans")}</a></p> : (
      <Form action={urls.self}>
        <button type="submit" className="button">{label}</button>
        <p className="muted small">{t("It takes a few minutes and uses some of this month's AI allowance. Once written, everyone going there in that season reads the same guide.")}</p>
      </Form>
    )
  );

  return (
    <div className="guide narrow-wide">
      <Back href={stay.url}>{stay.label}</Back>
      {!possible ? (
        <>
          <h1>{t("Place guide")}</h1>
          <p className="empty">{t("This stay's place has no city to write a guide about.")}</p>
        </>
      ) : !guide ? (
        <>
          <h1>{place}</h1>
          <p className="lede">{season}</p>
          {working ? <p className="card guide-wait under-way" role="status"><LogoMark working size={22} /><span>{t("Writing the guide… this page fills in when it is ready. You can leave and come back.")}</span></p> : (
            <>
              <p>{t("Nobody has asked for this guide yet.")}</p>
              {failed && <p className="error">{failed}</p>}
              {ask(t("Write this guide"))}
            </>
          )}
        </>
      ) : (
        <>
          <h1>{guide.city}, {guide.country}</h1>
          <p className="lede">{guide.season}</p>
          {other_language && <p className="muted small">{t("This guide hasn't been written in your language yet, so here it is in English.")}</p>}
          <nav className="guide-toc" aria-label={t("In this guide")}>
            {guide.sections.map((s) => <a key={s.key} href={`#${s.key}`}>{s.title}</a>)}
            {guide.phrases.length > 0 && <a href="#phrases">{t("Phrases")}</a>}
          </nav>
          {guide.sections.map((s) => (
            <section key={s.key} id={s.key}>
              <h2>{s.title}</h2>
              <Prose text={s.text} />
              {s.general && <p className="muted small">{t("From general knowledge: check before you rely on it.")}</p>}
            </section>
          ))}
          {guide.phrases.length > 0 && (
            <section id="phrases">
              <h2>{guide.phrase_language ? t("Phrases in {language}", { language: guide.phrase_language }) : t("Phrases")}</h2>
              <table className="guide-phrases">
                <thead><tr><th>{t("Say")}</th><th>{t("Sounds like")}</th><th>{t("Means")}</th></tr></thead>
                <tbody>
                  {guide.phrases.map((p) => <tr key={p.phrase}><td><b>{p.phrase}</b></td><td className="muted">{p.say}</td><td>{p.meaning}</td></tr>)}
                </tbody>
              </table>
            </section>
          )}
          <section className="guide-foot">
            <h2>{t("Sources")}</h2>
            <ul>{guide.sources.map((s) => <li key={s.url}><a href={s.url} rel="noopener noreferrer" target="_blank">{s.title}</a></li>)}</ul>
            <p className="muted small">
              {t("Written with AI from these sources and checked on {date}. It can be wrong or out of date: check opening hours, prices and entry rules on the official pages.", { date: guide.checked })}
            </p>
            {working ? <p className="muted small under-way" role="status"><LogoMark working size={20} />{t("Writing a new version…")}</p>
              : (guide.stale || other_language) && ask(other_language ? t("Write it in my language") : t("Write a fresh version"))}
            {failed && !working && <p className="error small">{failed}</p>}
            <p className="small"><a href={urls.shelf}>{t("All your guides")}</a></p>
          </section>
        </>
      )}
    </div>
  );
}
