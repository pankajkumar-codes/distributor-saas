import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "@fontsource-variable/geist/wght.css";
import "@fontsource-variable/geist-mono/wght.css";
import "@fontsource-variable/fraunces/opsz.css";
import { App } from "../src/App";
import "../src/styles.css";
import { teamRoutes } from "../src/team/routes";

// No service worker: this is not offered as an app to install.
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App routes={teamRoutes} />
  </StrictMode>,
);
