#!/bin/zsh
# Local backup trigger: dispatch each remaining slot today (UTC times), a few minutes after the primary time.
# Duplicates are no-ops because every job is idempotent on run_id.
R=wadhwaryan70-tty/anchorline-autopilot
GH=$(command -v gh || echo /Users/aryanwadhwa/.local/bin/gh)
for slot in "18:35 pm" "19:50 late" "20:35 exit" "21:35 mark"; do
  t=${slot% *}; job=${slot#* }
  target=$(date -u -j -f "%Y-%m-%d %H:%M" "$(date -u +%Y-%m-%d) $t" +%s)
  now=$(date -u +%s)
  [ $target -le $now ] && continue
  sleep $((target - now))
  $GH workflow run autopilot.yml -R $R -f job=$job && echo "$(date -u +%FT%TZ) dispatched $job"
done
