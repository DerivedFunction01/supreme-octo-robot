#!/usr/bin/env bash
# Deploy the tax prep UI with the frontend: regenerate the
# taxprep modules from the synced sample, verify the build,
# and state the publish step.
#
# The tax UI's source of record is tax-receipts/artifact/;
# the starter's spec-sync carries it to artifact/taxprep/
# in this repo (15 files; the generated items-data.js and
# the live items.yaml never sync). This script is the
# frontend half of the deploy: it regenerates the two
# modules the superapp consumes from the synced sample
# (client items + server initial-status), runs the
# artifact's verify form, and the publish itself rides the
# space publish pipeline from this source tree — after this
# script passes, publish the Workhorse Superapp space from
# artifact/ and record the deploy in tax-receipts
# artifact/DEPLOY.md (one line: date, source version, what
# went live).
#
# Removal-and-restore: deleting artifact/taxprep/ and
# re-running the filtered spec-sync restores the UI source
# byte-identical; re-running this script and re-publishing
# restores the deployed UI.
set -euo pipefail
cd "$(dirname "$0")"
python3 tools/generate_taxprep_items.py
bun run verify:client
bun run build:server
echo "taxprep deploy prepared: modules regenerated, client verified, server built — publish the space from this tree."
