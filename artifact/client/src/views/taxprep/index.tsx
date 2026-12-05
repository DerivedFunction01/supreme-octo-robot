// Taxprep view mount — the shell's contract surface for
// the Tax Prep app (INTEGRATION.md §2): one route, the
// prep list. The component is the ported tax prep client
// (./TaxPrepView); its data rides the one action layer
// against the server's taxprep actions, its list
// definition is generated from the synced sample
// (./items, by artifact/tools/generate_taxprep_items.py),
// and its styles are the synced component stylesheet
// (artifact/taxprep/src/app.css) over the kit-token
// adapter (./taxprep-theme.css) — per §9 the view composes
// on the kit's --ui-* tokens; the adapter is where the
// tax token names meet them.

import type { AppViewModule, ViewProps } from "../../lib/view-contract";
import { taxprepMeta } from "./meta";
import { TaxPrepView } from "./TaxPrepView";

import "../../../../taxprep/src/app.css";
import "./taxprep-theme.css";

function TaxPrepComponent(_props: ViewProps) {
  return (
    <div className="taxprep-view">
      <TaxPrepView />
    </div>
  );
}

export const taxprepView: AppViewModule = {
  ...taxprepMeta,
  Component: TaxPrepComponent,
};
