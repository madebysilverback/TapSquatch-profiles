#!/usr/bin/env bash
# Saves the robot's work even when someone else changed the library meanwhile.
# The game list (library/index.json) is never merged: it is rebuilt from the
# profiles after taking in the other changes, so it can't clash.
set -e
msg="$1"
git config user.name "Tapsquatch factory"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git checkout -- library/index.json 2>/dev/null || true      # rebuilt below
git add library/profiles factory/state.json
[ -f factory/candidates.json ] && git add factory/candidates.json
[ -f factory/candidates-date.txt ] && git add factory/candidates-date.txt
git diff --cached --quiet || git commit -q -m "$msg"
for attempt in 1 2 3; do
  git pull -q --rebase --autostash -X theirs origin main || { git rebase --abort 2>/dev/null; git pull -q --no-rebase -X ours origin main; }
  python -c "import sys; sys.path.insert(0, 'factory'); import common; print('library:', common.rebuild_index(), 'games')"
  git add library/index.json
  git diff --cached --quiet || git commit -q -m "Library: game list"
  if git push -q origin HEAD:main; then exit 0; fi
  sleep $((attempt * 5))
done
echo "Could not save after 3 tries"; exit 1
