// Item detail, expanded in place: lines, then controls for
// actionable items. Covered-auto items show lines only. On N/A
// items amount, notes, and upload disable; status stays live.
import { esc, fmtMoney, SOURCE_LABELS } from "../util.js";
import { statusControl } from "./status-control.js";
import { uploadControl } from "./upload-control.js";

export function itemDetail(view) {
  const { item, status, amount, note, uploads, uploading, message, amountError } = view;
  const lines = `
    <dl class="detail-lines">
      <div><dt>Why it counts</dt><dd>${esc(item.why)}</dd></div>
      <div><dt>Evidence needed</dt><dd>${esc(item.evidence)}</dd></div>
      <div><dt>Source</dt><dd>${esc(SOURCE_LABELS[item.source] || item.source)}${item.indexed_from ? ` · indexed from ${esc(item.indexed_from)}` : ""}</dd></div>
    </dl>`;
  // Informational rows (the not-deductible explanations) and
  // covered-auto items have no controls at all.
  if (status === "covered_auto" || (item.upload === false && status === "na" && !item.has_amount)) {
    return `<div class="detail">${lines}</div>`;
  }
  const off = status === "na";
  const amountBlock = item.has_amount ? `
    <div class="field">
      <label class="field-label" for="amount-${esc(item.slug)}">${esc(item.amount_label || "Amount")}</label>
      <input class="amount-input tp-num" id="amount-${esc(item.slug)}" type="text" inputmode="decimal"
        data-action="amount" data-slug="${esc(item.slug)}"
        value="${amount !== null ? esc(String(amount)) : ""}" placeholder="0.00" ${off ? "disabled" : ""}>
      ${amountError ? `<p class="field-error" role="alert">${esc(amountError)}</p>` : ""}
    </div>` : "";
  const noteBlock = `
    <div class="field">
      <label class="field-label" for="note-${esc(item.slug)}">Notes</label>
      <textarea class="note-area" id="note-${esc(item.slug)}" rows="2"
        data-action="note" data-slug="${esc(item.slug)}"
        placeholder="Anything worth remembering at filing time" ${off ? "disabled" : ""}>${esc(note)}</textarea>
    </div>`;
  return `
  <div class="detail">
    ${lines}
    <div class="field">
      <span class="field-label">Status</span>
      ${statusControl({ slug: item.slug, status, disabled: false })}
    </div>
    ${amountBlock}
    ${noteBlock}
    ${item.upload ? uploadControl({ item, uploads, uploading, message, disabled: off }) : ""}
  </div>`;
}
