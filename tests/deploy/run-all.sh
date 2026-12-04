#!/usr/bin/env bash
# Run the deploy-script regression suite (pytest wrapper; no root/network needed).
set -euo pipefail
cd "$(dirname "$0")/../.."
exec python -m pytest -o addopts="" -q tests/deploy "$@"
