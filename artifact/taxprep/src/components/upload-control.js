// Upload control: a button-styled multi-file input plus the item's
// uploaded-file list. States: idle, recording (disabled, "Saving…"),
// duplicate warning and error (message region), each file listed
// with its sync state as an ink label — never color alone.
import { esc, fmtSize, SYNC_LABELS } from "../util.js";

export function uploadControl({ item, uploads, uploading, message, disabled }) {
  const fileRows = uploads.map((u) => `
    <li class="file-row">
      <span class="file-name">${esc(u.original_name)}</span>
      <span class="file-meta tp-num">${fmtSize(u.size)}</span>
      <span class="file-sync${u.sync_state === "duplicate" ? " file-sync-dup" : ""}">${esc(SYNC_LABELS[u.sync_state] || u.sync_state)}</span>
    </li>`).join("");
  return `
  <div class="upload-block">
    <label class="upload-btn${uploading || disabled ? " upload-btn-off" : ""}">
      <input type="file" multiple accept=".pdf,.png,.jpg,.jpeg,.csv"
        data-action="upload" data-slug="${esc(item.slug)}" ${uploading || disabled ? "disabled" : ""}>
      <span>${uploading ? "Saving…" : "Add files"}</span>
    </label>
    <p class="upload-hint">PDF, PNG, JPG, or CSV, up to 10 MB each. Uploading here files the document under this item automatically.</p>
    ${message ? `<p class="upload-msg upload-msg-${esc(message.kind)}" role="alert">${esc(message.text)}</p>` : ""}
    ${uploads.length ? `<ul class="file-list">${fileRows}</ul>` : ""}
  </div>`;
}
