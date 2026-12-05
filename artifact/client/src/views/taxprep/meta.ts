// Taxprep view meta — the shell-facing half of the Taxprep
// mount (INTEGRATION.md §2): the nav, the active key, and
// the breadcrumb. Pure data and pure functions of the
// subroute, with no component imports, so the shell can
// import this module statically and render the full chrome
// from the first paint, while the view's component tree
// loads through the mount seam (./index assembles the full
// AppViewModule from this meta and its Component;
// src/App.tsx holds the seam).

import type { AppViewModule } from "../../lib/view-contract";

export const taxprepMeta: Omit<AppViewModule, "Component"> = {
  appId: "taxprep",
  nav: [{ key: "list", label: "Prep list", href: "#/taxprep" }],
  activeKey(subroute) {
    if (subroute === "/") return "list";
    return "";
  },
  crumb(subroute) {
    if (subroute === "/") return ["Tax Prep", "Prep list"];
    return ["Tax Prep"];
  },
};
