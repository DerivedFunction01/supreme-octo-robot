// Action transport: the only seam between the client and storage.
// Components never touch this module; the store does. Deployed, the
// server injects window.__taxprepActions; standalone, the same
// contract is implemented over localStorage (review only).

const LS_KEYS = {
  itemState: "tp_item_state",
  uploads: "tp_uploads",
  meta: "tp_meta",
};

function lsRead(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function lsWrite(key, value) {
  localStorage.setItem(key, JSON.stringify(value));
}

function defaultMeta() {
  return { tax_year: 2027, schema_version: 1, deployed_from: "repo source (standalone)", theme_mode: "auto" };
}

const localActions = {
  async getState() {
    const uploads = lsRead(LS_KEYS.uploads, []).map(({ content, ...meta }) => meta);
    return {
      item_state: lsRead(LS_KEYS.itemState, []),
      uploads,
      meta: { ...defaultMeta(), ...lsRead(LS_KEYS.meta, {}) },
    };
  },

  async setItemState({ slug, status, amount, note }) {
    const rows = lsRead(LS_KEYS.itemState, []);
    const row = { slug, status, amount, note, updated_at: new Date().toISOString() };
    const idx = rows.findIndex((r) => r.slug === slug);
    if (idx >= 0) rows[idx] = row;
    else rows.push(row);
    lsWrite(LS_KEYS.itemState, rows);
    return row;
  },

  async setMeta({ theme_mode }) {
    const meta = { ...defaultMeta(), ...lsRead(LS_KEYS.meta, {}), theme_mode };
    lsWrite(LS_KEYS.meta, meta);
    return meta;
  },

  async addUpload({ slug, original_name, mime, size, sha256, content }) {
    const uploads = lsRead(LS_KEYS.uploads, []);
    const duplicate = uploads.some(
      (u) => u.slug === slug && u.original_name === original_name && u.size === size && u.sync_state !== "duplicate"
    );
    const record = {
      id: `up-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      slug,
      original_name,
      mime,
      size,
      sha256,
      content,
      uploaded_at: new Date().toISOString(),
      sync_state: duplicate ? "duplicate" : "pending",
      repo_path: null,
    };
    uploads.push(record);
    lsWrite(LS_KEYS.uploads, uploads);
    if (!duplicate) {
      const rows = lsRead(LS_KEYS.itemState, []);
      const row = rows.find((r) => r.slug === slug);
      if (row && row.status === "needed") {
        row.status = "received";
        row.updated_at = new Date().toISOString();
        lsWrite(LS_KEYS.itemState, rows);
      }
    }
    const { content: _omit, ...meta } = record;
    return meta;
  },

  async listPendingUploads() {
    return lsRead(LS_KEYS.uploads, [])
      .filter((u) => u.sync_state === "pending")
      .map(({ content, ...meta }) => meta);
  },

  async getUploadContent({ id }) {
    const found = lsRead(LS_KEYS.uploads, []).find((u) => u.id === id);
    return found ? { id, content: found.content, sha256: found.sha256 } : null;
  },

  async markUploadsSynced({ ids, repo_paths }) {
    const uploads = lsRead(LS_KEYS.uploads, []);
    for (const u of uploads) {
      if (ids.includes(u.id)) {
        u.sync_state = "synced";
        u.repo_path = repo_paths[u.id] ?? null;
      }
    }
    lsWrite(LS_KEYS.uploads, uploads);
    return { updated: ids.length };
  },
};

export async function callAction(name, args = {}) {
  if (window.__taxprepActions && typeof window.__taxprepActions.call === "function") {
    return window.__taxprepActions.call(name, args);
  }
  const fn = localActions[name];
  if (!fn) throw new Error(`Unknown action: ${name}`);
  return fn(args);
}
