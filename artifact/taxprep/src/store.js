// The single store: owns state and every persistence call.
// Components receive props and emit events; only this module (via
// transport.js) talks to the artifact's actions.
import { ITEMS } from "./items-data.js";
import { callAction } from "./transport.js";

export const MAX_FILE_BYTES = 10 * 1024 * 1024; // app cap; platform limit verified at deploy, lower governs
export const ACCEPTED = [
  { ext: ".pdf", mime: "application/pdf" },
  { ext: ".png", mime: "image/png" },
  { ext: ".jpg", mime: "image/jpeg" },
  { ext: ".jpeg", mime: "image/jpeg" },
  { ext: ".csv", mime: "text/csv" },
];

const listeners = new Set();

export const store = {
  items: ITEMS.items,
  groups: ITEMS.groups,
  itemState: new Map(), // slug -> {status, amount, note, updated_at}
  uploads: [], // metadata records, no content
  meta: { tax_year: ITEMS.meta.tax_year, schema_version: ITEMS.meta.schema_version, deployed_from: "", theme_mode: "auto" },
  loaded: false,

  onChange(fn) {
    listeners.add(fn);
    return () => listeners.delete(fn);
  },
  emit() {
    for (const fn of listeners) fn();
  },

  async load() {
    const state = await callAction("getState");
    this.itemState = new Map(state.item_state.map((r) => [r.slug, r]));
    this.uploads = state.uploads;
    this.meta = { ...this.meta, ...state.meta };
    this.loaded = true;
    this.emit();
  },

  item(slug) {
    return this.items.find((i) => i.slug === slug);
  },

  // Covered-auto items have no state record by definition; every
  // other item's effective status is its stored status, falling back
  // to the seed's initial status.
  statusOf(item) {
    if (item.initial_status === "covered_auto") return "covered_auto";
    const row = this.itemState.get(item.slug);
    return row ? row.status : item.initial_status;
  },

  amountOf(item) {
    const row = this.itemState.get(item.slug);
    return row && row.amount !== null && row.amount !== undefined ? row.amount : null;
  },

  noteOf(item) {
    const row = this.itemState.get(item.slug);
    return row ? row.note || "" : "";
  },

  uploadsFor(slug) {
    return this.uploads.filter((u) => u.slug === slug);
  },

  progress() {
    let applicable = 0;
    let received = 0;
    for (const item of this.items) {
      const status = this.statusOf(item);
      if (status === "na") continue;
      applicable += 1;
      if (status === "received" || status === "covered_auto") received += 1;
    }
    return { applicable, received };
  },

  unsyncedCount() {
    return this.uploads.filter((u) => u.sync_state === "pending").length;
  },

  async setStatus(item, status) {
    const row = await callAction("setItemState", {
      slug: item.slug,
      status,
      amount: this.amountOf(item),
      note: this.noteOf(item),
    });
    this.itemState.set(item.slug, row);
    this.emit();
  },

  async setAmount(item, amount) {
    const row = await callAction("setItemState", {
      slug: item.slug,
      status: this.statusOf(item),
      amount,
      note: this.noteOf(item),
    });
    this.itemState.set(item.slug, row);
    this.emit();
  },

  async setNote(item, note) {
    const row = await callAction("setItemState", {
      slug: item.slug,
      status: this.statusOf(item),
      amount: this.amountOf(item),
      note,
    });
    this.itemState.set(item.slug, row);
    this.emit();
  },

  async setThemeMode(mode) {
    this.meta = await callAction("setMeta", { theme_mode: mode });
    this.emit();
  },

  resolvedTheme() {
    if (this.meta.theme_mode === "light" || this.meta.theme_mode === "dark") return this.meta.theme_mode;
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  },

  // Returns a list of per-file outcomes: {name, ok, duplicate, error}
  async addFiles(item, files) {
    const outcomes = [];
    for (const file of files) {
      const outcome = await this.addOneFile(item, file);
      outcomes.push(outcome);
    }
    this.emit();
    return outcomes;
  },

  async addOneFile(item, file) {
    const lower = file.name.toLowerCase();
    const accepted = ACCEPTED.some((a) => lower.endsWith(a.ext));
    if (!accepted) return { name: file.name, ok: false, error: "unsupported type (PDF, PNG, JPG, or CSV only)" };
    if (file.size > MAX_FILE_BYTES) return { name: file.name, ok: false, error: "over the 10 MB per-file cap" };
    const buffer = await file.arrayBuffer();
    const digest = await crypto.subtle.digest("SHA-256", buffer);
    const sha256 = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
    let binary = "";
    const bytes = new Uint8Array(buffer);
    for (let i = 0; i < bytes.length; i += 0x8000) {
      binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    }
    const record = await callAction("addUpload", {
      slug: item.slug,
      original_name: file.name,
      mime: file.type || "application/octet-stream",
      size: file.size,
      sha256,
      content: btoa(binary),
    });
    this.uploads.push(record);
    if (record.sync_state === "duplicate") {
      return { name: file.name, ok: true, duplicate: true };
    }
    // First successful upload flips needed -> received (the action
    // does the same server-side for items that already have a row).
    if (this.statusOf(item) === "needed") {
      const row = await callAction("setItemState", {
        slug: item.slug,
        status: "received",
        amount: this.amountOf(item),
        note: this.noteOf(item),
      });
      this.itemState.set(item.slug, row);
    }
    return { name: file.name, ok: true, duplicate: false };
  },
};
