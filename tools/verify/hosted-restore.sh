#!/usr/bin/env bash
# tools/verify/hosted-restore.sh
# restore every zone's private assets into the named checkouts, or a frozen/NAME baseline, printing nothing the store calls them

set -euo pipefail
log="$(mktemp)"
fail() {
  echo "Unable to restore: $1" >&2
  # Drive's own messages can name folder ids, so only the kind of failure is shown
  grep -oiE 'invalid_grant|unauthorized|not found|rate ?limit|quota|no space left|cache miss|differs' "$log" | sort -u >&2 || true
  exit 1
}

for checkout in "$@"; do
  # a baseline's archives for the zone in $ZONE, whose name may go on with the part of it
  if [[ "$checkout" == frozen/* ]]; then
    rclone copy "ASSETS:dependencies/gate-baselines/${checkout#frozen/}" "$checkout" \
      --include /shas.txt --include "/archives/${ZONE%%/*}-*.sb3" >> "$log" 2>&1 || fail "$checkout"
    [[ -s "$checkout/shas.txt" ]] || fail "$checkout, which has no shas.txt"
    continue
  fi
  rclone copy ASSETS:dependencies/turbowarp-extensions/v1 "$checkout/reference/turbowarp-extensions" >> "$log" 2>&1 \
    || fail "$checkout extensions"
  (cd "$checkout" && npm run -s assets:restore -- --zone multi --remote ASSETS:assets) >> "$log" 2>&1 || fail "$checkout assets"
done
echo "Restored $*"
