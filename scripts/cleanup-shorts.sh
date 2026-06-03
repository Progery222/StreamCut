#!/usr/bin/env bash
# Thin wrapper around `python -m scripts.cleanup_processed` running inside the
# streamcut-backend container. Forwards all flags through.
#
# Examples:
#   ./cleanup-shorts.sh --shorts --dry-run
#   ./cleanup-shorts.sh --shorts --yes
#   ./cleanup-shorts.sh --all --older-than 7 --yes
#   ./cleanup-shorts.sh --help
#
# See docs/deploy/cleanup-shorts-runbook.md for the full reference.

set -euo pipefail

CONTAINER="${STREAMCUT_BACKEND_CONTAINER:-streamcut-backend}"

if ! docker ps --format '{{.Names}}' | grep -qx "$CONTAINER"; then
    echo "ERROR: container '$CONTAINER' is not running." >&2
    echo "Start the stack first: cd ~/repos/streamcut && docker compose up -d" >&2
    exit 1
fi

# `-it` would break in non-interactive contexts (cron, CI). Drop -t when stdin
# is not a TTY so confirmation prompts still work in pipes/scripts.
DOCKER_FLAGS=(exec)
if [ -t 0 ] && [ -t 1 ]; then
    DOCKER_FLAGS+=(-it)
else
    DOCKER_FLAGS+=(-i)
fi

exec docker "${DOCKER_FLAGS[@]}" "$CONTAINER" python -m scripts.cleanup_processed "$@"
