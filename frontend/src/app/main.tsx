import { Component, type ReactNode, StrictMode, useEffect } from "react";
import { createRoot } from "react-dom/client";
import "../styles/app.css";
import "../styles/plans.css";
import "../styles/shell.css";
import "../styles/trips.css";
import "../styles/people.css";
import "../styles/account.css";
import "../styles/explore.css";
import { Ask } from "./components/Ask";
import { Layout } from "./layout/Layout";
import { report, watchErrors } from "./lib/errors";
import { keepOffline, keepSubscribed } from "./lib/device";
import { SharedProvider, start, toPart, useRouter } from "./lib/router";
import type { PageData } from "./types";
import { loadLanguage, t } from "../i18n";

class Boundary extends Component<{ children: ReactNode; at: string }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(error: Error) { report(error.message, "react", 0, 0, error.stack); }
  componentDidUpdate(before: { at: string }) {
    if (before.at !== this.props.at && this.state.failed) this.setState({ failed: false });
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <>
        <h1>{t("Something went wrong")}</h1>
        <p>{t("This page couldn't be shown. It has been logged, and nothing you saved is lost.")}</p>
        <p><a className="button" href={location.href} data-native>{t("Reload")}</a></p>
      </>
    );
  }
}

function App() {
  const { page, Component: Page, key, wide } = useRouter();
  // Opened at a part of a page: it wasn't there yet when the browser looked for it.
  useEffect(() => { toPart(location.hash); }, []);
  return (
    <SharedProvider value={page.shared}>
      <Layout wide={wide}>
        <Boundary at={page.url}>
          <Page key={key} {...page.props} />
        </Boundary>
      </Layout>
      <Ask />
    </SharedProvider>
  );
}

const page = JSON.parse(document.getElementById("page")!.textContent!) as PageData;
watchErrors(page.shared.csrf, !!page.shared.user);
keepOffline(!!page.shared.user);
if (page.shared.user) void keepSubscribed(page.shared.user.push_key, page.shared.csrf).catch(() => { /* tried again next time */ });
const catalogues = import.meta.glob("../i18n/locales/*.json", { import: "default" });
// The words first: pages may use them as soon as they load.
void loadLanguage(page.shared.language, catalogues).then(() => start(page)).then(() => {
  createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
});
