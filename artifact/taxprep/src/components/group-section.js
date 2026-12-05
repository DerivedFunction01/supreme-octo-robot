// Group section: header row (name + received/applicable count) over
// the stacked item rows. Only the not-deductible group collapses
// (design rules matrices); its header is a toggle button.
import { esc } from "../util.js";

export function groupSection({ group, rowsHtml, received, applicable, collapsed, collapsible }) {
  const head = `
    <span class="group-title">${esc(group.name)}</span>
    <span class="group-count tp-num">${received} of ${applicable}</span>
    ${collapsible ? `<span class="chev${collapsed ? "" : " chev-open"}" aria-hidden="true">›</span>` : ""}`;
  return `
  <section class="group" aria-label="${esc(group.name)}">
    ${collapsible
      ? `<button type="button" class="group-head group-toggle" data-action="toggle-group" data-slug="${esc(group.slug)}" aria-expanded="${collapsed ? "false" : "true"}">${head}</button>`
      : `<div class="group-head">${head}</div>`}
    ${collapsed ? "" : `<div class="group-items">${rowsHtml}</div>`}
  </section>`;
}
