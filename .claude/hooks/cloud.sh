#!/bin/sh
# SessionStart hook: a cloud session starts on an empty computer, so get what the tests need.
[ "$CLAUDE_CODE_REMOTE" = true ] || exit 0
set -e
cd "$CLAUDE_PROJECT_DIR"
uv sync --locked >&2
npm ci --prefix phone >&2
git config core.hooksPath .githooks
