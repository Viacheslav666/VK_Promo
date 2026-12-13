#!/usr/bin/env bash
# Run only against the bundled disposable database; never use deployment credentials.
set -euo pipefail
cd "$(dirname "$0")/.."
(cd backend && VK_PROMO_RUN_POSTGRES_TESTS=1 python -m unittest discover -s tests -v)
(cd frontend && npm test && npm run build)
