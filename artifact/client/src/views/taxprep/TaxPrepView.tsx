// Taxprep view component — the tax prep UI in the one
// client's view form (INTEGRATION.md §2). Ported from the
// standalone tax prep space's React client, which is itself
// the port of the canonical vanilla client
// (tax-receipts artifact/src/, synced to artifact/taxprep/):
// same store semantics, same components, same behaviour,
// backed by the superapp server's taxprep actions through
// the one action layer (../../lib/actions).
//
// Integration deltas from the standalone: appearance is the
// shell's (INTEGRATION.md §1) — the standalone's own theme
// control and document-level theme write do not carry; the
// view's colours come from the kit tokens through the
// --tp-* adapter (./taxprep-theme.css) over the synced
// component stylesheet. The header title's year is the
// served meta tax_year, not a literal.

import {
useCallback,
useEffect,
useMemo,
useRef,
useState,
type ChangeEvent,
} from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { bytesToBase64 } from "@hatch/space-sdk/client";
import { api, type ApiResponse } from "../../lib/actions";
import { GROUPS, ITEMS, type Item } from "./items";

type StateData = ApiResponse<typeof api, "taxprepGetState">;
type Status = "needed" | "received" | "na" | "covered_auto";

const MAX_FILE_BYTES = 10 * 1024 * 1024;
const ACCEPTED_EXTS = [".pdf", ".png", ".jpg", ".jpeg", ".csv"];

const STATUS_LABELS: Record<Status, string> = {
  needed: "Needed",
  received: "Received",
  na: "N/A",
  covered_auto: "Covered automatically",
};

const TAX_CALL_LABELS: Record<Item["tax_call"], string> = {
  federal: "Federal",
  state_only: "State only",
  both: "Federal + state",
  reporting_only: "Needed to file",
  not_deductible: "Not deductible",
};

const APPLICABILITY_BADGES: Partial<Record<Item["applicability"], string>> = {
  conditional: "Conditional",
  owner_enabled: "Optional",
};

const SOURCE_LABELS: Record<string, string> = {
  upload: "Upload here",
  myPay: "myPay — retrieved automatically",
  employer: "Issued by the employer — upload it here",
  nelnet: "Nelnet",
  bank: "Bank-issued form — upload it here",
  orders: "Orders / LES — upload here",
  owner_note: "Your own records",
};

const SYNC_LABELS: Record<string, string> = {
  pending: "Pending sync",
  synced: "Synced",
  duplicate: "Duplicate — not logged twice",
};


function fmtMoney(n: number): string {
  return (
    "$" +
    n.toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })
  );
}

function fmtSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

async function sha256AndBase64(file: File): Promise<{ sha256: string; content: string }> {
  const buffer = await file.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  const sha256 = [...new Uint8Array(digest)]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
  return { sha256, content: bytesToBase64(new Uint8Array(buffer)) };
}

interface ItemView {
  item: Item;
  status: Status;
  amount: number | null;
  note: string;
  uploads: StateData["uploads"];
}

export function TaxPrepView() {
  const queryClient = useQueryClient();
  const stateQuery = useQuery({
    queryKey: ["taxprep-state"],
    queryFn: () => api.taxprepGetState({}),
  });

  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const [collapsedGroups, setCollapsedGroups] = useState<ReadonlySet<string>>(
    () => new Set(GROUPS.filter((g) => g.collapsed).map((g) => g.slug)),
  );
  const [messages, setMessages] = useState<
    ReadonlyMap<string, { kind: string; text: string }>
  >(new Map());
  const [amountErrors, setAmountErrors] = useState<ReadonlyMap<string, string>>(
    new Map(),
  );
  const [uploading, setUploading] = useState<ReadonlySet<string>>(new Set());
  // Drafts keep in-flight typing local; commits happen on change
  // (blur / Enter), exactly like the reference client's change events.
  const [amountDrafts, setAmountDrafts] = useState<ReadonlyMap<string, string>>(
    new Map(),
  );
  const [noteDrafts, setNoteDrafts] = useState<ReadonlyMap<string, string>>(
    new Map(),
  );

  const data = stateQuery.data;


  const invalidate = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["taxprep-state"] });
  }, [queryClient]);

  const setItemStateMutation = useMutation({
    mutationFn: (args: {
      slug: string;
      status: "needed" | "received" | "na";
      amount: number | null;
      note: string;
    }) => api.taxprepSetItemState(args),
    onSuccess: invalidate,
  });


  const stateBySlug = useMemo(() => {
    const map = new Map<string, StateData["item_state"][number]>();
    for (const row of data?.item_state ?? []) map.set(row.slug, row);
    return map;
  }, [data]);

  const uploadsBySlug = useMemo(() => {
    const map = new Map<string, StateData["uploads"]>();
    for (const u of data?.uploads ?? []) {
      const list = map.get(u.slug);
      if (list) list.push(u);
      else map.set(u.slug, [u]);
    }
    return map;
  }, [data]);

  const viewFor = useCallback(
    (item: Item): ItemView => {
      const row = stateBySlug.get(item.slug);
      const status: Status =
        item.initial_status === "covered_auto"
          ? "covered_auto"
          : (row?.status ?? item.initial_status);
      return {
        item,
        status,
        amount: row?.amount ?? null,
        note: row?.note ?? "",
        uploads: uploadsBySlug.get(item.slug) ?? [],
      };
    },
    [stateBySlug, uploadsBySlug],
  );

  const progress = useMemo(() => {
    let applicable = 0;
    let received = 0;
    for (const item of ITEMS) {
      const status = viewFor(item).status;
      if (status === "na") continue;
      applicable += 1;
      if (status === "received" || status === "covered_auto") received += 1;
    }
    return { applicable, received };
  }, [viewFor]);

  const unsynced = useMemo(
    () => (data?.uploads ?? []).filter((u) => u.sync_state === "pending").length,
    [data],
  );

  if (stateQuery.isPending) {
    return <p className="loading">Loading your prep list…</p>;
  }
  if (stateQuery.isError || !data) {
    const loadError =
      stateQuery.error instanceof Error ? stateQuery.error.message : "";
    const ownerRequired = loadError.includes("only the owner");
    return (
      <main className="column">
        <p className="loading">
          {ownerRequired ? loadError : "The prep list could not be loaded."}{" "}
          <button
            type="button"
            className="theme-btn"
            onClick={() => void stateQuery.refetch()}
          >
            Try again
          </button>
        </p>
      </main>
    );
  }

  const toggleItem = (slug: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(slug)) next.delete(slug);
      else next.add(slug);
      return next;
    });
  };

  const toggleGroup = (slug: string) => {
    setCollapsedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(slug)) next.delete(slug);
      else next.add(slug);
      return next;
    });
  };

  const setStatus = (view: ItemView, status: "needed" | "received" | "na") => {
    setMessages((prev) => {
      const next = new Map(prev);
      next.delete(view.item.slug);
      return next;
    });
    setItemStateMutation.mutate({
      slug: view.item.slug,
      status,
      amount: view.amount,
      note: view.note,
    });
  };

  const commitAmount = (view: ItemView) => {
    const slug = view.item.slug;
    const draft = amountDrafts.get(slug);
    if (draft === undefined) return;
    const raw = draft.replace(/[$,]/g, "").trim();
    if (raw === "") {
      setAmountErrors((prev) => {
        const next = new Map(prev);
        next.delete(slug);
        return next;
      });
      setItemStateMutation.mutate({
        slug,
        status: view.status === "covered_auto" ? "needed" : view.status,
        amount: null,
        note: view.note,
      });
      return;
    }
    const value = Number(raw);
    if (!Number.isFinite(value) || value < 0) {
      setAmountErrors((prev) => {
        const next = new Map(prev);
        next.set(
          slug,
          "Enter an amount like 412.30 — the saved value was not changed.",
        );
        return next;
      });
      return;
    }
    setAmountErrors((prev) => {
      const next = new Map(prev);
      next.delete(slug);
      return next;
    });
    setItemStateMutation.mutate({
      slug,
      status: view.status === "covered_auto" ? "needed" : view.status,
      amount: Math.round(value * 100) / 100,
      note: view.note,
    });
  };

  const commitNote = (view: ItemView) => {
    const slug = view.item.slug;
    const draft = noteDrafts.get(slug);
    if (draft === undefined || draft === view.note) return;
    setItemStateMutation.mutate({
      slug,
      status: view.status === "covered_auto" ? "needed" : view.status,
      amount: view.amount,
      note: draft,
    });
  };

  const handleFiles = async (view: ItemView, files: File[]) => {
    const slug = view.item.slug;
    if (!files.length) return;
    setUploading((prev) => new Set(prev).add(slug));
    setMessages((prev) => {
      const next = new Map(prev);
      next.delete(slug);
      return next;
    });
    const parts: string[] = [];
    let anyError = false;
    let anyDuplicate = false;
    for (const file of files) {
      const lower = file.name.toLowerCase();
      if (!ACCEPTED_EXTS.some((ext) => lower.endsWith(ext))) {
        parts.push(
          `${file.name}: unsupported type (PDF, PNG, JPG, or CSV only).`,
        );
        anyError = true;
        continue;
      }
      if (file.size > MAX_FILE_BYTES) {
        parts.push(`${file.name}: over the 10 MB per-file cap.`);
        anyError = true;
        continue;
      }
      try {
        const { sha256, content } = await sha256AndBase64(file);
        const record = await api.taxprepAddUpload({
          slug,
          original_name: file.name,
          mime: file.type || "application/octet-stream",
          size: file.size,
          sha256,
          content,
        });
        if (record.sync_state === "duplicate") {
          parts.push(`${file.name} was already added — skipped as a duplicate.`);
          anyDuplicate = true;
        }
      } catch {
        parts.push(`${file.name}: could not be saved — try again.`);
        anyError = true;
      }
    }
    if (!parts.length) {
      parts.push("Saved under this item — pending sync to the repo.");
    }
    setMessages((prev) => {
      const next = new Map(prev);
      next.set(slug, {
        kind: anyError ? "error" : anyDuplicate ? "warn" : "ok",
        text: parts.join(" "),
      });
      return next;
    });
    setUploading((prev) => {
      const next = new Set(prev);
      next.delete(slug);
      return next;
    });
    invalidate();
  };

  const pct =
    progress.applicable > 0
      ? Math.round((progress.received / progress.applicable) * 100)
      : 0;
  const complete =
    progress.applicable > 0 && progress.received === progress.applicable;

  return (
    <>
      <header className="app-header">
        <div className="header-top">
          <h1 className="app-title">Tax prep — {data.meta.tax_year}</h1>
        </div>
        <div className="header-progress">
          <span className="progress-count tp-num">
            {progress.received} of {progress.applicable} ready
            {complete ? " — All set" : ""}
          </span>
          {unsynced > 0 ? (
            <span className="badge badge-outline tp-num">
              {unsynced} unsynced
            </span>
          ) : null}
        </div>
        <div
          className="bar"
          role="progressbar"
          aria-valuenow={progress.received}
          aria-valuemin={0}
          aria-valuemax={progress.applicable}
        >
          <div className="bar-fill" style={{ width: `${pct}%` }} />
        </div>
      </header>

      <main className="column">
        {GROUPS.map((group) => {
          const items = ITEMS.filter((i) => i.group === group.slug);
          let gApplicable = 0;
          let gReceived = 0;
          for (const item of items) {
            const status = viewFor(item).status;
            if (status === "na") continue;
            gApplicable += 1;
            if (status === "received" || status === "covered_auto")
              gReceived += 1;
          }
          const collapsible = group.slug === "not-deductible";
          const collapsed = collapsedGroups.has(group.slug);
          const head = (
            <>
              <span className="group-title">{group.name}</span>
              <span className="group-count tp-num">
                {gReceived} of {gApplicable}
              </span>
              {collapsible ? (
                <span
                  className={`chev${collapsed ? "" : " chev-open"}`}
                  aria-hidden="true"
                >
                  ›
                </span>
              ) : null}
            </>
          );
          return (
            <section key={group.slug} className="group" aria-label={group.name}>
              {collapsible ? (
                <button
                  type="button"
                  className="group-head group-toggle"
                  aria-expanded={collapsed ? "false" : "true"}
                  aria-label={`${group.name} group`}
                  onClick={() => toggleGroup(group.slug)}
                >
                  {head}
                </button>
              ) : (
                <div className="group-head">{head}</div>
              )}
              {collapsed ? null : (
                <div className="group-items">
                  {items.map((item) => {
                    const view = viewFor(item);
                    return (
                      <ItemRow
                        key={item.slug}
                        view={view}
                        expanded={expanded.has(item.slug)}
                        uploading={uploading.has(item.slug)}
                        message={messages.get(item.slug) ?? null}
                        amountError={amountErrors.get(item.slug) ?? null}
                        amountDraft={amountDrafts.get(item.slug)}
                        noteDraft={noteDrafts.get(item.slug)}
                        onToggle={() => toggleItem(item.slug)}
                        onStatus={(s) => setStatus(view, s)}
                        onAmountDraft={(v) =>
                          setAmountDrafts((prev) => {
                            const next = new Map(prev);
                            next.set(item.slug, v);
                            return next;
                          })
                        }
                        onAmountCommit={() => commitAmount(view)}
                        onNoteDraft={(v) =>
                          setNoteDrafts((prev) => {
                            const next = new Map(prev);
                            next.set(item.slug, v);
                            return next;
                          })
                        }
                        onNoteCommit={() => commitNote(view)}
                        onFiles={(files) => void handleFiles(view, files)}
                      />
                    );
                  })}
                </div>
              )}
            </section>
          );
        })}
        <footer className="app-footer">
          Tax year {data.meta.tax_year} · Schema v{data.meta.schema_version} ·
          Deployed from {data.meta.deployed_from || "—"}
        </footer>
      </main>
    </>
  );
}

interface RowProps {
  view: ItemView;
  expanded: boolean;
  uploading: boolean;
  message: { kind: string; text: string } | null;
  amountError: string | null;
  amountDraft: string | undefined;
  noteDraft: string | undefined;
  onToggle: () => void;
  onStatus: (status: "needed" | "received" | "na") => void;
  onAmountDraft: (value: string) => void;
  onAmountCommit: () => void;
  onNoteDraft: (value: string) => void;
  onNoteCommit: () => void;
  onFiles: (files: File[]) => void;
}

function ItemRow(props: RowProps) {
  const { view, expanded } = props;
  const { item, status, amount } = view;
  const dotClass = status === "covered_auto" ? "covered" : status;
  const badge = APPLICABILITY_BADGES[item.applicability];
  return (
    <article className="item">
      <button
        type="button"
        className="row-head"
        aria-expanded={expanded ? "true" : "false"}
        aria-label={item.name}
        onClick={props.onToggle}
      >
        <span className={`dot dot-${dotClass}`} aria-hidden="true" />
        <span className="row-main">
          <span className={`row-name${status === "na" ? " row-name-na" : ""}`}>
            {item.name}
          </span>
          <span className="row-sub">
            <span className="status-word">{STATUS_LABELS[status]}</span>
            <span className="badge badge-outline">
              {TAX_CALL_LABELS[item.tax_call]}
            </span>
            {badge ? <span className="badge badge-outline">{badge}</span> : null}
          </span>
        </span>
        {amount !== null ? (
          <span className="row-amount tp-num">{fmtMoney(amount)}</span>
        ) : null}
        <span className={`chev${expanded ? " chev-open" : ""}`} aria-hidden="true">
          ›
        </span>
      </button>
      {expanded ? <ItemDetail {...props} /> : null}
    </article>
  );
}

function ItemDetail(props: RowProps) {
  const { view, uploading, message, amountError } = props;
  const { item, status, amount, note, uploads } = view;
  const fileInputRef = useRef<HTMLInputElement>(null);

  const lines = (
    <dl className="detail-lines">
      <div>
        <dt>Why it counts</dt>
        <dd>{item.why}</dd>
      </div>
      <div>
        <dt>Evidence needed</dt>
        <dd>{item.evidence}</dd>
      </div>
      <div>
        <dt>Source</dt>
        <dd>
          {SOURCE_LABELS[item.source] ?? item.source}
          {item.indexed_from ? ` · indexed from ${item.indexed_from}` : ""}
        </dd>
      </div>
    </dl>
  );

  // Informational rows (the not-deductible explanations) and
  // covered-auto items have no controls at all.
  if (
    status === "covered_auto" ||
    (item.upload === false && status === "na" && !item.has_amount)
  ) {
    return <div className="detail">{lines}</div>;
  }

  const off = status === "na";
  const amountValue =
    props.amountDraft ?? (amount !== null ? String(amount) : "");
  const noteValue = props.noteDraft ?? note;

  const onFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files ? Array.from(e.target.files) : [];
    e.target.value = "";
    if (files.length) props.onFiles(files);
  };

  return (
    <div className="detail">
      {lines}
      <div className="field">
        <span className="field-label">Status</span>
        <div className="seg" role="radiogroup" aria-label={`Status for ${item.name}`}>
          {(["needed", "received", "na"] as const).map((value) => (
            <label
              key={value}
              className={`seg-option${value === status ? " seg-on" : ""}`}
            >
              <input
                type="radio"
                name={`status-${item.slug}`}
                value={value}
                checked={value === status}
                onChange={() => props.onStatus(value)}
              />
              <span>{STATUS_LABELS[value]}</span>
            </label>
          ))}
        </div>
      </div>

      {item.has_amount ? (
        <div className="field">
          <label className="field-label" htmlFor={`amount-${item.slug}`}>
            {item.amount_label ?? "Amount"}
          </label>
          <input
            className="amount-input tp-num"
            id={`amount-${item.slug}`}
            type="text"
            inputMode="decimal"
            aria-label={item.amount_label ?? "Amount"}
            value={amountValue}
            placeholder="0.00"
            disabled={off}
            onChange={(e) => props.onAmountDraft(e.target.value)}
            onBlur={props.onAmountCommit}
          />
          {amountError ? (
            <p className="field-error" role="alert">
              {amountError}
            </p>
          ) : null}
        </div>
      ) : null}

      <div className="field">
        <label className="field-label" htmlFor={`note-${item.slug}`}>
          Notes
        </label>
        <textarea
          className="note-area"
          id={`note-${item.slug}`}
          rows={2}
          aria-label={`Notes for ${item.name}`}
          placeholder="Anything worth remembering at filing time"
          disabled={off}
          value={noteValue}
          onChange={(e) => props.onNoteDraft(e.target.value)}
          onBlur={props.onNoteCommit}
        />
      </div>

      {item.upload ? (
        <div className="upload-block">
          <label
            className={`upload-btn${uploading || off ? " upload-btn-off" : ""}`}
          >
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept=".pdf,.png,.jpg,.jpeg,.csv"
              aria-label={`Add files for ${item.name}`}
              disabled={uploading || off}
              onChange={onFileChange}
            />
            <span>{uploading ? "Saving…" : "Add files"}</span>
          </label>
          <p className="upload-hint">
            PDF, PNG, JPG, or CSV, up to 10 MB each. Uploading here files the
            document under this item automatically.
          </p>
          {message ? (
            <p className={`upload-msg upload-msg-${message.kind}`} role="alert">
              {message.text}
            </p>
          ) : null}
          {uploads.length ? (
            <ul className="file-list">
              {uploads.map((u) => (
                <li key={u.id} className="file-row">
                  <span className="file-name">{u.original_name}</span>
                  <span className="file-meta tp-num">{fmtSize(u.size)}</span>
                  <span
                    className={`file-sync${u.sync_state === "duplicate" ? " file-sync-dup" : ""}`}
                  >
                    {SYNC_LABELS[u.sync_state] ?? u.sync_state}
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
