#!/usr/bin/env bash
# Item 31 (#756): choose the commit the deploy workflow builds. No argument (or an empty one) keeps the latest main,
# the commit the workflow was started on. An argument rolls back: it must be a full or short commit id that is
# already on origin/main, so nothing that skipped review can be deployed this way. Checks that commit out and writes
# `commit=<full id>` to $GITHUB_OUTPUT and TF_VAR_git_sha to $GITHUB_ENV (the migrator runs again for a new id).
set -euo pipefail

wanted="${1:-}"
if [ -z "$wanted" ]; then
  commit=$(git rev-parse HEAD)
else
  if ! [[ "$wanted" =~ ^[0-9a-f]{7,40}$ ]]; then
    echo "Not a commit id: '$wanted'. Use 7 to 40 lowercase hex characters from the commit list of main." >&2
    exit 1
  fi
  git fetch --quiet origin main
  if ! commit=$(git rev-parse --verify --quiet "${wanted}^{commit}"); then
    echo "No commit $wanted in this repository." >&2
    exit 1
  fi
  if ! git merge-base --is-ancestor "$commit" origin/main; then
    echo "Commit $commit is not on main. Only a commit that is already on main can be deployed." >&2
    exit 1
  fi
  git checkout --quiet --detach "$commit"
  echo "Rolling back: deploying $commit ($(git log -1 --format='%cs %s' "$commit"))"
fi

echo "commit=$commit" >> "${GITHUB_OUTPUT:-/dev/null}"
echo "TF_VAR_git_sha=$commit" >> "${GITHUB_ENV:-/dev/null}"
