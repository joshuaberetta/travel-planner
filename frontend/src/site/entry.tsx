// The homepage in the browser. The HTML is already there (pre-rendered by
// scripts/build-site.mjs), so the page reads without this; it adds the
// menu, the monthly/yearly switch, the lines demo and the animations.
import { hydrateRoot } from "react-dom/client";
import Home from "./Home";
import "./site.css";

hydrateRoot(document.getElementById("root")!, <Home />);
