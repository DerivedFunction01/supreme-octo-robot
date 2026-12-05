// Taxprep actions for the superapp server: the tax prep
// storage contract (tax-receipts artifact/README.md) —
// getState, setItemState, setMeta, addUpload,
// listPendingUploads, getUploadContent, markUploadsSynced —
// over the space's own database (ctx.db), in the per-app
// module form the aggregator (../actions.ts) spreads.
//
// Duplicate rule: an upload whose original_name and size
// match an existing (non-duplicate) upload on the same
// item is stored with sync_state = duplicate and is never
// counted or synced twice. A first successful
// (non-duplicate) upload flips the item's status from
// needed to received.

import { defineAction, z, type ActionsModule, type Ctx } from "@hatch/space-sdk";
import { and, eq, inArray, isNull } from "drizzle-orm";
import * as schema from "./schema";
import { INITIAL_STATUS } from "./initial-status";

const statusEnum = z.enum(["needed", "received", "na"]);
const syncStateEnum = z.enum(["pending", "synced", "duplicate"]);
const themeModeEnum = z.enum(["auto", "light", "dark"]);

const itemStateRow = z.object({
  slug: z.string(),
  status: statusEnum,
  amount: z.number().nullable(),
  note: z.string(),
  updated_at: z.string(),
});

const uploadMeta = z.object({
  id: z.string(),
  slug: z.string(),
  original_name: z.string(),
  mime: z.string(),
  size: z.number(),
  sha256: z.string(),
  uploaded_at: z.string(),
  sync_state: syncStateEnum,
  repo_path: z.string().nullable(),
});

const metaObject = z.object({
  tax_year: z.number(),
  schema_version: z.number(),
  deployed_from: z.string(),
  theme_mode: themeModeEnum,
});

type MetaObject = z.infer<typeof metaObject>;

const META_DEFAULTS: Record<string, string> = {
  tax_year: "2027",
  schema_version: "1",
  deployed_from: "tax-receipts 6208ff6",
  theme_mode: "auto",
};

// deployed_from is set at deploy time, not by the client: the
// server code carries the source version it was deployed from
// (the tax-receipts source the spec-sync carried in) and
// loadMeta brings the stored row up to that version on read.
const DEPLOYED_FROM = "tax-receipts 6208ff6";

async function loadMeta(ctx: Ctx): Promise<MetaObject> {
  const db = ctx.db<typeof schema>();
  const rows = await db.select().from(schema.meta);
  const stored = new Map(rows.map((r) => [r.key, r.value]));
  const missing = Object.entries(META_DEFAULTS).filter(([k]) => !stored.has(k));
  if (missing.length > 0) {
    await db
      .insert(schema.meta)
      .values(missing.map(([key, value]) => ({ key, value })));
    for (const [k, v] of missing) stored.set(k, v);
  }
  if (stored.get("deployed_from") !== DEPLOYED_FROM) {
    await db
      .insert(schema.meta)
      .values({ key: "deployed_from", value: DEPLOYED_FROM })
      .onConflictDoUpdate({
        target: schema.meta.key,
        set: { value: DEPLOYED_FROM },
      });
    stored.set("deployed_from", DEPLOYED_FROM);
  }
  const themeRaw = stored.get("theme_mode") ?? "auto";
  return {
    tax_year: Number(stored.get("tax_year") ?? "2027"),
    schema_version: Number(stored.get("schema_version") ?? "1"),
    deployed_from: stored.get("deployed_from") ?? DEPLOYED_FROM,
    theme_mode:
      themeRaw === "light" || themeRaw === "dark" ? themeRaw : "auto",
  };
}

function toUploadMeta(row: typeof schema.uploads.$inferSelect) {
  return {
    id: row.id,
    slug: row.slug,
    original_name: row.originalName,
    mime: row.mime,
    size: row.size,
    sha256: row.sha256,
    uploaded_at: row.uploadedAt,
    sync_state: row.syncState,
    repo_path: row.repoPath,
  };
}

export const taxprepActions = {
  taxprepGetState: defineAction({
    description: "Load the full tax prep state: every item's saved status, amount and note, all upload metadata, and the app meta (tax year, schema version, deployed-from version, theme mode).",
    request: z.object({}),
    response: z.object({
      item_state: z.array(itemStateRow),
      uploads: z.array(uploadMeta),
      meta: metaObject,
    }),
    async handler(ctx): Promise<{
      item_state: z.infer<typeof itemStateRow>[];
      uploads: z.infer<typeof uploadMeta>[];
      meta: MetaObject;
    }> {
      const db = ctx.db<typeof schema>();
      const stateRows = await db.select().from(schema.itemState);
      const uploadRows = await db.select().from(schema.uploads);
      return {
        item_state: stateRows.map((r) => ({
          slug: r.slug,
          status: r.status,
          amount: r.amount,
          note: r.note,
          updated_at: r.updatedAt,
        })),
        uploads: uploadRows.map(toUploadMeta),
        meta: await loadMeta(ctx),
      };
    },
  }),

  taxprepSetItemState: defineAction({
    description: "Save one prep item's status (needed, received, or N/A), amount, and note.",
    request: z.object({
      slug: z.string().min(1),
      status: statusEnum,
      amount: z.number().nullable(),
      note: z.string(),
    }),
    response: itemStateRow,
    async handler(ctx, args): Promise<z.infer<typeof itemStateRow>> {
      const db = ctx.db<typeof schema>();
      const row = {
        slug: args.slug,
        status: args.status,
        amount: args.amount,
        note: args.note,
        updatedAt: new Date().toISOString(),
      };
      await db
        .insert(schema.itemState)
        .values(row)
        .onConflictDoUpdate({
          target: schema.itemState.slug,
          set: {
            status: row.status,
            amount: row.amount,
            note: row.note,
            updatedAt: row.updatedAt,
          },
        });
      ctx.invalidateQueries();
      return {
        slug: row.slug,
        status: row.status,
        amount: row.amount,
        note: row.note,
        updated_at: row.updatedAt,
      };
    },
  }),

  taxprepSetMeta: defineAction({
    description: "Update app meta settings, currently the theme mode (auto, light, or dark).",
    request: z.object({ theme_mode: themeModeEnum.optional() }),
    response: metaObject,
    async handler(ctx, args): Promise<MetaObject> {
      if (args.theme_mode !== undefined) {
        const db = ctx.db<typeof schema>();
        await db
          .insert(schema.meta)
          .values({ key: "theme_mode", value: args.theme_mode })
          .onConflictDoUpdate({
            target: schema.meta.key,
            set: { value: args.theme_mode },
          });
        ctx.invalidateQueries();
      }
      return loadMeta(ctx);
    },
  }),

  taxprepAddUpload: defineAction({
    description: "Store one uploaded document against a prep item, applying the duplicate rule and flipping a needed item to received on its first successful upload.",
    request: z.object({
      slug: z.string().min(1),
      original_name: z.string().min(1),
      mime: z.string().min(1),
      size: z.number().int().nonnegative(),
      sha256: z.string().min(1),
      content: z.string(),
    }),
    response: uploadMeta,
    async handler(ctx, args): Promise<z.infer<typeof uploadMeta>> {
      const db = ctx.db<typeof schema>();
      const siblings = await db
        .select()
        .from(schema.uploads)
        .where(eq(schema.uploads.slug, args.slug));
      const duplicate = siblings.some(
        (u) =>
          u.originalName === args.original_name &&
          u.size === args.size &&
          u.syncState !== "duplicate",
      );
      const record = {
        id: `up-${crypto.randomUUID()}`,
        slug: args.slug,
        originalName: args.original_name,
        mime: args.mime,
        size: args.size,
        sha256: args.sha256,
        content: args.content,
        uploadedAt: new Date().toISOString(),
        syncState: duplicate ? ("duplicate" as const) : ("pending" as const),
        repoPath: null,
      };
      await db.insert(schema.uploads).values(record);
      if (!duplicate) {
        // First successful upload flips needed -> received. The flip
        // is an upsert, not a plain insert: when the item's row
        // already exists — created by an earlier upload's flip or by
        // setItemState — a plain insert fails on the slug primary
        // key and the whole addUpload call returns a server error
        // even though the upload record itself was stored. Insert
        // with onConflictDoNothing creates the row only when it is
        // missing, and the conditional update then flips an existing
        // needed row, touching only the status so any amount and
        // note already on the row are preserved.
        const now = new Date().toISOString();
        if (INITIAL_STATUS[args.slug] === "needed") {
          await db
            .insert(schema.itemState)
            .values({
              slug: args.slug,
              status: "received",
              amount: null,
              note: "",
              updatedAt: now,
            })
            .onConflictDoNothing({ target: schema.itemState.slug });
        }
        await db
          .update(schema.itemState)
          .set({ status: "received", updatedAt: now })
          .where(
            and(
              eq(schema.itemState.slug, args.slug),
              eq(schema.itemState.status, "needed"),
            ),
          );
      }
      ctx.invalidateQueries();
      return toUploadMeta(record);
    },
  }),

  taxprepListPendingUploads: defineAction({
    description: "List metadata for uploads still pending sync to the tax-receipts repo.",
    request: z.object({}),
    response: z.object({ uploads: z.array(uploadMeta) }),
    async handler(ctx): Promise<{ uploads: z.infer<typeof uploadMeta>[] }> {
      const db = ctx.db<typeof schema>();
      const rows = await db
        .select()
        .from(schema.uploads)
        .where(eq(schema.uploads.syncState, "pending"));
      return { uploads: rows.map(toUploadMeta) };
    },
  }),

  taxprepGetUploadContent: defineAction({
    description: "Fetch one upload's stored base64 content and sha256 by its id, for the repo sync.",
    request: z.object({ id: z.string().min(1) }),
    response: z
      .object({ id: z.string(), content: z.string(), sha256: z.string() })
      .nullable(),
    async handler(ctx, args) {
      const db = ctx.db<typeof schema>();
      const rows = await db
        .select()
        .from(schema.uploads)
        .where(eq(schema.uploads.id, args.id));
      const found = rows[0];
      if (!found) return null;
      return { id: found.id, content: found.content, sha256: found.sha256 };
    },
  }),

  taxprepMarkUploadsSynced: defineAction({
    description: "Mark uploads as synced to the repo, recording each file's repo path.",
    request: z.object({
      ids: z.array(z.string()),
      repo_paths: z.record(z.string(), z.string().nullable()).default({}),
    }),
    response: z.object({ updated: z.number() }),
    async handler(ctx, args): Promise<{ updated: number }> {
      const db = ctx.db<typeof schema>();
      let updated = 0;
      for (const id of args.ids) {
        const result = await db
          .update(schema.uploads)
          .set({
            syncState: "synced",
            repoPath: args.repo_paths[id] ?? null,
          })
          .where(eq(schema.uploads.id, id))
          .returning({ id: schema.uploads.id });
        updated += result.length;
      }
      if (updated > 0) ctx.invalidateQueries();
      return { updated };
    },
  }),

  // One-time cleanup of the 2026-10-26 mock test batch, run once
  // against production as this edit's post-submit action. Deletes
  // only the mock-named upload records (five records across four
  // file names: the 1098-E was uploaded twice, once as a duplicate)
  // and the four item_state rows that batch created, which hold the
  // restored residue shape (status needed, amount null, empty note).
  // The residue-shape guard means a row the user has since edited
  // is left alone. Meta is never touched.
  taxprepClearMockTestData: defineAction({
    description: "One-time cleanup that deletes the 2026-10-26 mock test uploads and the item-state rows that batch created.",
    request: z.object({}),
    response: z.object({
      uploads_deleted: z.number(),
      item_state_deleted: z.number(),
    }),
    async handler(ctx): Promise<{
      uploads_deleted: number;
      item_state_deleted: number;
    }> {
      const db = ctx.db<typeof schema>();
      const deletedUploads = await db
        .delete(schema.uploads)
        .where(
          inArray(schema.uploads.originalName, [
            "mock-1098e.pdf",
            "mock-donation-receipt.pdf",
            "mock-ezpass-statement.csv",
            "mock-toll-receipt.png",
          ]),
        )
        .returning({ id: schema.uploads.id });
      const deletedState = await db
        .delete(schema.itemState)
        .where(
          and(
            inArray(schema.itemState.slug, [
              "student-loan-interest",
              "charitable-donations",
              "ezpass-statements",
              "reservist-travel",
            ]),
            eq(schema.itemState.status, "needed"),
            isNull(schema.itemState.amount),
            eq(schema.itemState.note, ""),
          ),
        )
        .returning({ slug: schema.itemState.slug });
      if (deletedUploads.length > 0 || deletedState.length > 0) {
        ctx.invalidateQueries();
      }
      return {
        uploads_deleted: deletedUploads.length,
        item_state_deleted: deletedState.length,
      };
    },
  }),
} satisfies ActionsModule;
