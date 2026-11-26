#!/usr/bin/env bash
# Daily brief pipeline (host side). Called by brief.service at 07:00.
#   1. collect  (container)  → /srv/appdata/brief/runs/<date>/input.json
#   2. claude -p (host, Claude Code subscription — no API key) → claude.json
#   3. deliver  (container)  → Discord #daily-brief
# Usage: run.sh [--date YYYY-MM-DD] [--dry-run] [--skip-collect] [--skip-model]
set -euo pipefail

REPO=/srv/homelab
STACK=$REPO/stacks/brief
STATE=/srv/appdata/brief
DATE=$(date +%F)
DRY=""; SKIP_COLLECT=""; SKIP_MODEL=""
while [[ $# -gt 0 ]]; do
  case $1 in
    --date) DATE=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --skip-collect) SKIP_COLLECT=1; shift ;;
    --skip-model) SKIP_MODEL=1; shift ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
done
RUN=$STATE/runs/$DATE
MODEL=${BRIEF_MODEL:-sonnet}
export PATH="$HOME/.local/bin:$PATH"

cd "$REPO"
if [[ -z $SKIP_COLLECT ]]; then
  echo "[brief] collect…"
  docker compose exec -T brief python -m brief collect
fi
[[ -f $RUN/input.json ]] || { echo "[brief] no $RUN/input.json" >&2; exit 1; }

if [[ -z $SKIP_MODEL ]]; then
  echo "[brief] model ($MODEL)…"
  # Empty cwd so no CLAUDE.md / project memory is loaded; no tools. (--bare would skip the subscription login.)
  CWD=$STATE/claude-cwd; mkdir -p "$CWD"; cd "$CWD"
  if ! claude -p --model "$MODEL" --tools "" --no-session-persistence \
        --output-format json --json-schema "$(cat "$STACK/schema.json")" \
        --system-prompt "$(cat "$STACK/prompt.md")" \
        "Today's collected data is the JSON on stdin. Write the brief as JSON matching the schema." \
        < "$RUN/input.json" > "$RUN/claude.json"; then
    echo "[brief] claude -p failed:" >&2; tail -c 600 "$RUN/claude.json" >&2; exit 1
  fi
  python3 - "$RUN/claude.json" <<'EOF'
import json, sys
j = json.load(open(sys.argv[1]))
if j.get("is_error") or j.get("subtype", "success") != "success":
    print("[brief] model returned an error:", json.dumps(j)[:600], file=sys.stderr); sys.exit(1)
u = j.get("usage", {})
print(f"[brief] model ok: {u.get('output_tokens')} out tokens, {j.get('duration_api_ms', 0)/1000:.0f}s")
EOF
  cd "$REPO"
fi

echo "[brief] deliver…"
docker compose exec -T brief python -m brief deliver --date "$DATE" ${DRY:+--dry-run}
