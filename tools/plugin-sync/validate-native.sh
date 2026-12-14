#!/usr/bin/env bash
# Run on real files only. Native manifest validation alone can miss malformed skill YAML.
set -euo pipefail
cd "$(dirname "$0")/../.."
claude plugin validate .
for manifest in plugins/*/.claude-plugin/plugin.json; do
  claude plugin validate "${manifest%/.claude-plugin/plugin.json}"
done
