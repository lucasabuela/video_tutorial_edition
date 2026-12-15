import { InternationalizationProvider } from "@astryxdesign/core/i18n";
import frFR from "@astryxdesign/core/locales/fr-FR.generated.js";
import { Theme } from "@astryxdesign/core/theme";
import { neutralTheme } from "@astryxdesign/theme-neutral/built";
import "@astryxdesign/core/reset.css";
import "@astryxdesign/core/astryx.css";
import "@astryxdesign/theme-neutral/theme.css";

import { Chat } from "./Chat";
import "./AstryxTheme.css";

export function App() {
  return (
    <Theme theme={neutralTheme} mode="system">
      <InternationalizationProvider locale="fr-FR" messages={{ "fr-FR": frFR }}>
        <div className="tutogen-astryx">
          <Chat />
        </div>
      </InternationalizationProvider>
    </Theme>
  );
}
