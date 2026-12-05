// Composition root: renders the app from the store, owns the view
// state (expanded items, the collapsed group, per-item messages),
// and delegates every event at the root. Components stay pure.
import { store } from "./store.js";
import { header } from "./components/header.js";
import { groupSection } from "./components/group-section.js";
import { itemRow } from "./components/item-row.js";

const app = document.getElementById("app");

const ui = {
  expanded: new Set(),
  collapsedGroups: new Set(store.groups.filter((g) => g.collapsed).map((g) => g.slug)),
  messages: new Map(), // slug -> {kind, text}
  amountErrors: new Map(), // slug -> text
  uploading: new Set(), // slug
};

function viewFor(item) {
  return {
    item,
    status: store.statusOf(item),
    amount: store.amountOf(item),
    note: store.noteOf(item),
    uploads: store.uploadsFor(item.slug),
    expanded: ui.expanded.has(item.slug),
    uploading: ui.uploading.has(item.slug),
    message: ui.messages.get(item.slug) || null,
    amountError: ui.amountErrors.get(item.slug) || null,
  };
}

function groupCounts(items) {
  let applicable = 0;
  let received = 0;
  for (const item of items) {
    const status = store.statusOf(item);
    if (status === "na") continue;
    applicable += 1;
    if (status === "received" || status === "covered_auto") received += 1;
  }
  return { applicable, received };
}

function render() {
  document.documentElement.dataset.theme = store.resolvedTheme();
  if (!store.loaded) {
    app.innerHTML = `<p class="loading">Loading your prep list…</p>`;
    return;
  }
  const progress = store.progress();
  const sections = store.groups.map((group) => {
    const items = store.items.filter((i) => i.group === group.slug);
    const counts = groupCounts(items);
    const collapsible = group.slug === "not-deductible";
    return groupSection({
      group,
      rowsHtml: items.map((item) => itemRow(viewFor(item))).join(""),
      received: counts.received,
      applicable: counts.applicable,
      collapsed: ui.collapsedGroups.has(group.slug),
      collapsible,
    });
  }).join("");
  app.innerHTML = `
    ${header({ ...progress, unsynced: store.unsyncedCount(), themeMode: store.meta.theme_mode, taxYear: store.meta.tax_year })}
    <main class="column">
      ${sections}
      <footer class="app-footer">Tax year ${store.meta.tax_year} · Schema v${store.meta.schema_version} · Deployed from ${store.meta.deployed_from || "—"}</footer>
    </main>`;
}

app.addEventListener("click", (event) => {
  const toggle = event.target.closest('[data-action="toggle-item"]');
  if (toggle) {
    const slug = toggle.dataset.slug;
    if (ui.expanded.has(slug)) ui.expanded.delete(slug);
    else ui.expanded.add(slug);
    render();
    return;
  }
  const groupToggle = event.target.closest('[data-action="toggle-group"]');
  if (groupToggle) {
    const slug = groupToggle.dataset.slug;
    if (ui.collapsedGroups.has(slug)) ui.collapsedGroups.delete(slug);
    else ui.collapsedGroups.add(slug);
    render();
    return;
  }
  if (event.target.closest('[data-action="theme-cycle"]')) {
    const order = ["auto", "light", "dark"];
    const next = order[(order.indexOf(store.meta.theme_mode) + 1) % order.length];
    store.setThemeMode(next);
  }
});

app.addEventListener("change", async (event) => {
  const el = event.target;
  const action = el.dataset ? el.dataset.action : null;
  if (!action) return;
  const slug = el.dataset.slug;
  const item = store.item(slug);
  if (!item) return;

  if (action === "status") {
    ui.messages.delete(slug);
    await store.setStatus(item, el.value);
  } else if (action === "amount") {
    const raw = el.value.replace(/[$,]/g, "").trim();
    if (raw === "") {
      ui.amountErrors.delete(slug);
      await store.setAmount(item, null);
      return;
    }
    const value = Number(raw);
    if (!Number.isFinite(value) || value < 0) {
      ui.amountErrors.set(slug, "Enter an amount like 198.20 — the saved value was not changed.");
      render();
      return;
    }
    ui.amountErrors.delete(slug);
    await store.setAmount(item, Math.round(value * 100) / 100);
  } else if (action === "note") {
    await store.setNote(item, el.value);
  } else if (action === "upload") {
    const files = [...el.files];
    if (!files.length) return;
    ui.uploading.add(slug);
    ui.messages.delete(slug);
    render();
    const outcomes = await store.addFiles(item, files);
    const parts = [];
    for (const o of outcomes) {
      if (!o.ok) parts.push(`${o.name}: ${o.error}.`);
      else if (o.duplicate) parts.push(`${o.name} was already added — skipped as a duplicate.`);
    }
    if (!parts.length) parts.push("Saved under this item — pending sync to the repo.");
    ui.messages.set(slug, { kind: outcomes.some((o) => !o.ok) ? "error" : outcomes.some((o) => o.duplicate) ? "warn" : "ok", text: parts.join(" ") });
    ui.uploading.delete(slug);
    render();
  }
});

store.onChange(render);
render();
store.load();
