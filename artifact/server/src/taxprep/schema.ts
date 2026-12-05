// Drizzle schema for the tax prep artifact, per the canonical source
// (~/workspace/tax-receipts/artifact/README.md, "Storage schema").
//
// Three record sets; the seeded list itself ships in the client
// (items.json) and state lives here, keyed by item slug, so a list
// update never wipes state.

import { integer, real, sqliteTable, text } from "drizzle-orm/sqlite-core";

export const itemState = sqliteTable("item_state", {
  slug: text("slug").primaryKey(),
  status: text("status", { enum: ["needed", "received", "na"] }).notNull(),
  amount: real("amount"),
  note: text("note").notNull().default(""),
  updatedAt: text("updated_at").notNull(),
});

export const uploads = sqliteTable("uploads", {
  id: text("id").primaryKey(),
  slug: text("slug").notNull(),
  originalName: text("original_name").notNull(),
  mime: text("mime").notNull(),
  size: integer("size").notNull(),
  sha256: text("sha256").notNull(),
  content: text("content").notNull(),
  uploadedAt: text("uploaded_at").notNull(),
  syncState: text("sync_state", {
    enum: ["pending", "synced", "duplicate"],
  }).notNull(),
  repoPath: text("repo_path"),
});

export const meta = sqliteTable("meta", {
  key: text("key").primaryKey(),
  value: text("value").notNull(),
});
