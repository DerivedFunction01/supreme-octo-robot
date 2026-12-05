// Small shared helpers for components (no design values here).

export function esc(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

export function fmtMoney(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return "";
  return "$" + Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function fmtSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export const STATUS_LABELS = {
  needed: "Needed",
  received: "Received",
  na: "N/A",
  covered_auto: "Covered automatically",
};

export const TAX_CALL_LABELS = {
  federal: "Federal",
  state_only: "State only",
  both: "Federal + state",
  reporting_only: "Needed to file",
  not_deductible: "Not deductible",
};

export const APPLICABILITY_BADGES = {
  conditional: "Conditional",
  owner_enabled: "Optional",
};

export const SOURCE_LABELS = {
  upload: "Upload here",
  pay_portal: "Pay portal — retrieved automatically",
  employer: "Issued by the employer — upload it here",
  loan_servicer: "Loan servicer",
  bank: "Bank-issued form — upload it here",
  orders: "Orders / LES — upload here",
  owner_note: "Your own records",
};

export const SYNC_LABELS = {
  pending: "Pending sync",
  synced: "Synced",
  duplicate: "Duplicate — not logged twice",
};
