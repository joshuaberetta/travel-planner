/* The assistant's own page: your one conversation with Vee. The same one opens
   in the dock on every other page. */
import { useEffect, useMemo, useState } from "react";
import { Chat } from "@/components/Chat";
import { Icon } from "@/components/Icon";
import { PageHead } from "@/components/bits";
import { ask } from "../lib/ask";
import { broughtAlong, type ChatState, type Thing, useAssistant } from "@/lib/assistant";
import { t } from "../../i18n";

interface Props extends ChatState { things: Thing[]; adding: boolean; at: number | null; by_hand: { label: string; url: string }[] }

export default function Assistant({ things, adding, at, by_hand, ...first }: Props) {
  // The + leads here again and again: each time a new object, so it opens anew.
  const opened = useMemo(() => ({ open: adding }), [adding, things]); // eslint-disable-line react-hooks/exhaustive-deps
  const assistant = useAssistant(first);
  const [about, setAbout] = useState<Thing | null>(null);
  useEffect(() => { setAbout(broughtAlong()); }, [opened]);
  const [telling, setTelling] = useState(false);
  const clear = async () => {
    if (await ask(t("Clear the conversation? All messages go and can't be brought back. What Vee changed in your plans stays."), t("Clear"), true)) await assistant.clear();
  };
  return (
    <div className="assistant">
      <PageHead title="Vee">
        <button type="button" className="chat-tool chat-info" aria-expanded={telling} aria-label={t("How Vee uses your plans")} title={t("How Vee uses your plans")} onClick={() => setTelling((on) => !on)}><Icon name="info" /></button>
        {assistant.state.turns.length > 0 && <button type="button" className="button secondary" disabled={assistant.busy} onClick={clear}>{t("Clear the conversation")}</button>}
      </PageHead>
      <Chat assistant={assistant} things={things} about={about} at={at} adding={opened} by_hand={by_hand} telling={telling} told={() => setTelling(false)} />
    </div>
  );
}
