/* The assistant's own page: your conversations down the side, the open one
   beside them. The same conversations open in the dock on every other page. */
import { useEffect } from "react";
import { Chat } from "@/components/Chat";
import { Icon } from "@/components/Icon";
import { PageHead } from "@/components/bits";
import { ask } from "../lib/ask";
import { type ChatState, type Thing, useAssistant } from "@/lib/assistant";
import { t } from "../../i18n";

interface Props extends ChatState { things: Thing[] }

export const wide = true;

export default function Assistant({ things, ...first }: Props) {
  const assistant = useAssistant(first, first.chat);
  const { state, busy } = assistant;

  // The address follows the open conversation, so a reload or a shared tab lands on it.
  useEffect(() => {
    const path = state.chat ? `/assistant/${state.chat}/` : "/assistant/";
    if (location.pathname !== path) history.replaceState(history.state, "", path);
  }, [state.chat]);

  const remove = async (id: number, title: string) => {
    if (!(await ask(t("Delete “{title}”? This can't be undone.", { title }), t("Delete"), true))) return;
    await assistant.remove(id);
  };

  return (
    <>
      <PageHead title={t("Assistant")}>
        <button type="button" className="button secondary" disabled={busy || state.chat === null} onClick={() => assistant.open(null)}><Icon name="plus" /> {t("New conversation")}</button>
      </PageHead>
      <div className="assistant">
        <nav className="assistant-list" aria-label={t("Conversations")}>
          {state.chats.length === 0 && <p className="muted small">{t("Your conversations will be listed here.")}</p>}
          <ul>
            {state.chats.map((c) => (
              <li key={c.id} className={c.id === state.chat ? "on" : ""}>
                <button type="button" className="assistant-open" aria-current={c.id === state.chat ? "true" : undefined} onClick={() => assistant.open(c.id)}>
                  {c.working && <span className="chat-dot" aria-label={t("Working on it…")} />}{c.title}
                </button>
                <button type="button" className="assistant-delete" aria-label={t("Delete “{title}”", { title: c.title })} onClick={() => remove(c.id, c.title)}><Icon name="trash" /></button>
              </li>
            ))}
          </ul>
        </nav>
        <section className="assistant-main" aria-label={state.title || t("New conversation")}>
          <Chat assistant={assistant} things={things} />
        </section>
      </div>
    </>
  );
}
