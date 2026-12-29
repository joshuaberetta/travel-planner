/* How to connect an assistant: three steps for each, the address to copy, and
   what to say first. The steps follow each assistant's own help pages, checked
   on 29 December 2026: check them again when a menu there is said to differ. */
import { t, T } from "../../i18n";
import { CopyField } from "./CopyField";

const HELP = {
  claude: "https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp",
  chatgpt: "https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt",
};
const away = { target: "_blank", rel: "noreferrer" };

export function ConnectSteps({ address }: { address: string }) {
  return (
    <div className="connect-steps">
      <div className="two-col">
        <section aria-labelledby="connect-claude">
          <h3 id="connect-claude">Claude</h3>
          <ol className="steps">
            <li><T text="On a computer, open <a>Claude's connectors page</a>, press “Add” and choose a custom connector." a={<a href="https://claude.ai/customize/connectors" {...away} />} /></li>
            <li>{t("Paste the address below, press “Continue”, then “Add”. Leave the sign-in settings as they are.")}</li>
            <li>{t("Press “Connect” and sign in to Vagemo. It then works in Claude on your phone too.")}</li>
          </ol>
          <p className="small"><a href={HELP.claude} {...away}>{t("Claude's help page")}</a></p>
        </section>
        <section aria-labelledby="connect-chatgpt">
          <h3 id="connect-chatgpt">ChatGPT</h3>
          <ol className="steps">
            <li>{t("In ChatGPT on the web, open “Plugins”, press the plus button and choose “Add custom MCP server”.")}</li>
            <li>{t("Name it Vagemo, paste the address below under “Connection”, choose OAuth, accept the warning and press “Create as a plugin”.")}</li>
            <li>{t("Find it under your plugins, install it and sign in to Vagemo.")}</li>
          </ol>
          <p className="muted small">{t("We haven't tried ChatGPT with Vagemo yet, so a step may differ. Its help page lists this for Business, Enterprise and Edu plans.")}</p>
          <p className="small"><a href={HELP.chatgpt} {...away}>{t("ChatGPT's help page")}</a></p>
        </section>
      </div>
      <CopyField value={address} label={t("Connector address")} />
      <p>{t("Then say, for example:")}</p>
      <ul>
        <li>{t("“Add my stay in Lisbon from 3 to 10 May.”")}</li>
        <li>{t("“Who will be near me this spring?”")}</li>
        <li>{t("“What do I still need to book for my next trip?”")}</li>
      </ul>
    </div>
  );
}
