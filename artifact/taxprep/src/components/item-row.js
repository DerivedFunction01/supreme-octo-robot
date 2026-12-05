// Item row: status dot + ink status word (never color alone), the
// item name, outline badges for the tax call and applicability, the
// recorded amount, and a chevron. The whole head is one button; the
// detail region opens below it, in place.
import { esc, fmtMoney, STATUS_LABELS, TAX_CALL_LABELS, APPLICABILITY_BADGES } from "../util.js";
import { itemDetail } from "./item-detail.js";

export function itemRow(view) {
  const { item, status, amount, expanded } = view;
  const dotClass = status === "covered_auto" ? "covered" : status;
  const badge = APPLICABILITY_BADGES[item.applicability];
  return `
  <article class="item">
    <button type="button" class="row-head" data-action="toggle-item" data-slug="${esc(item.slug)}"
      aria-expanded="${expanded ? "true" : "false"}">
      <span class="dot dot-${dotClass}" aria-hidden="true"></span>
      <span class="row-main">
        <span class="row-name${status === "na" ? " row-name-na" : ""}">${esc(item.name)}</span>
        <span class="row-sub">
          <span class="status-word">${esc(STATUS_LABELS[status])}</span>
          <span class="badge badge-outline">${esc(TAX_CALL_LABELS[item.tax_call])}</span>
          ${badge ? `<span class="badge badge-outline">${esc(badge)}</span>` : ""}
        </span>
      </span>
      ${amount !== null ? `<span class="row-amount tp-num">${esc(fmtMoney(amount))}</span>` : ""}
      <span class="chev${expanded ? " chev-open" : ""}" aria-hidden="true">›</span>
    </button>
    ${expanded ? itemDetail(view) : ""}
  </article>`;
}
