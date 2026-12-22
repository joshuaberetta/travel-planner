/* The homepage as HTML, for scripts/build-site.mjs. */
import { renderToString } from "react-dom/server";
import Home from "./Home";

export * from "./head";
export const render = () => renderToString(<Home />);
