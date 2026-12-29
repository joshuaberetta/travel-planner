/* The assistant's own page: your one conversation with Vee. The same one opens
   in the dock on every other page. */
import { Chat } from "@/components/Chat";
import { PageHead } from "@/components/bits";
import { ask } from "../lib/ask";
import { type ChatState, type Thing, useAssistant } from "@/lib/assistant";
import { t } from "../../i18n";

interface Props extends ChatState { things: Thing[] }

export default function Assistant({ things, ...first }: Props) {
  const assistant = useAssistant(first);
  const clear = async () => {
    if (await ask(t("Clear the conversation? All messages go and can't be brought back. What Vee changed in your plans stays."), t("Clear"), true)) await assistant.clear();
  };
  return (
    <div className="assistant">
      <PageHead title="Vee">
        {assistant.state.turns.length > 0 && <button type="button" className="button secondary" disabled={assistant.busy} onClick={clear}>{t("Clear the conversation")}</button>}
      </PageHead>
      <Chat assistant={assistant} things={things} />
    </div>
  );
}
