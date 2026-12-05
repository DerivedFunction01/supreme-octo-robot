// Status control: a three-option radio group rendered as segmented
// buttons (Needed / Received / N/A). Absent — not disabled — on
// covered-auto items; the caller decides whether to include it.
import { esc, STATUS_LABELS } from "../util.js";

const OPTIONS = ["needed", "received", "na"];

export function statusControl({ slug, status, disabled }) {
  const options = OPTIONS.map((value) => `
    <label class="seg-option${value === status ? " seg-on" : ""}">
      <input type="radio" name="status-${esc(slug)}" value="${value}"
        data-action="status" data-slug="${esc(slug)}"
        ${value === status ? "checked" : ""} ${disabled ? "disabled" : ""}>
      <span>${esc(STATUS_LABELS[value])}</span>
    </label>`).join("");
  return `<div class="seg" role="radiogroup" aria-label="Status">${options}</div>`;
}
