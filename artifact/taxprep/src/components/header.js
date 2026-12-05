// Progress header: sticky; counts, progress bar, unsynced badge,
// theme control. Props in, markup out; events are handled by the
// root delegation in main.js via data-action attributes.
import { esc } from "../util.js";

const THEME_LABELS = { auto: "Auto", light: "Light", dark: "Dark" };

export function header({ received, applicable, unsynced, themeMode, taxYear }) {
  const pct = applicable > 0 ? Math.round((received / applicable) * 100) : 0;
  const complete = applicable > 0 && received === applicable;
  return `
  <header class="app-header">
    <div class="header-top">
      <h1 class="app-title">Tax prep — ${esc(String(taxYear ?? ""))}</h1>
      <button type="button" class="theme-btn" data-action="theme-cycle" aria-label="Theme mode">
        Theme: ${esc(THEME_LABELS[themeMode] || "Auto")}
      </button>
    </div>
    <div class="header-progress">
      <span class="progress-count tp-num">${received} of ${applicable} ready${complete ? " — All set" : ""}</span>
      ${unsynced > 0 ? `<span class="badge badge-outline tp-num">${unsynced} unsynced</span>` : ""}
    </div>
    <div class="bar" role="progressbar" aria-valuenow="${received}" aria-valuemin="0" aria-valuemax="${applicable}">
      <div class="bar-fill" style="width: ${pct}%"></div>
    </div>
  </header>`;
}
