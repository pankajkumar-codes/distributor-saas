#!/usr/bin/env bash
# Builds build/<name>.zip for the arm64 Python 3.15 Lambda runtime (LLD-0 §8).
#   app.zip       the API, worker and mailer Lambdas (one artefact, three handlers:
#                 app.api.handler, app.worker.handler and app.mailer.handler)
#   migrator.zip  migrator.handler.handler, with every module's migrations,
#                 platform_common's (as module "platform") and refdata/ (LLD-0 §6)
# Usage: scripts/build_lambda.sh app   (or: migrator, all)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TARGETS=(app migrator)
MAX_ZIP_BYTES=$((40 * 1000 * 1000)) # 80% of Lambda's 50 MB direct-upload limit

deps() {
  # manylinux_2_28 too: psycopg-binary 3.3 ships aarch64 wheels for glibc 2.28 only (#559). The Lambda Python 3.15
  # runtime is Amazon Linux 2023 (glibc 2.34), so both tags run there.
  python3 -m pip install --quiet --platform manylinux2014_aarch64 --platform manylinux_2_28_aarch64 --implementation cp \
    --python-version 3.15 --only-binary=:all: -t "$1" "${@:2}"
}

build() {
  local name="$1" out="$ROOT/build/$1"
  rm -rf "$out" "$out.zip"
  mkdir -p "$out"
  if [ "$name" = migrator ]; then
    deps "$out" -r "$ROOT/migrator/requirements.txt"
    cp -r "$ROOT/migrator/migrator" "$out/"
    for d in "$ROOT"/app/src/app/modules/*/migrations; do
      mkdir -p "$out/migrations/$(basename "$(dirname "$d")")"
      cp "$d"/*.sql "$out/migrations/$(basename "$(dirname "$d")")/"
    done
    mkdir -p "$out/migrations/platform"
    cp "$ROOT"/libs/platform_common/migrations/*.sql "$out/migrations/platform/"
    cp -r "$ROOT/refdata" "$out/refdata"
  else
    # Runtime dependencies from app/pyproject.toml, without the app itself.
    deps "$out" $(python3 -c "import tomllib; print(' '.join(tomllib.load(open('$ROOT/app/pyproject.toml','rb'))['project']['dependencies']))")
    # botocore carries every AWS service's model; keep only the ones the app calls (issue #558).
    python3 "$ROOT/scripts/trim_botocore.py" "$out"
    # SQLAlchemy's test kit and three databases' drivers we don't use, for the size budget (D-230).
    rm -rf "$out"/sqlalchemy/testing "$out"/sqlalchemy/dialects/{mssql,mysql,oracle}
    cp -r "$ROOT/app/src/app" "$out/"
    find "$out/app" -type d \( -name tests -o -name migrations \) -prune -exec rm -rf {} +
    cp -r "$ROOT/libs/platform_common/platform_common" "$out/"
    # Template files ship with the app (LLD-0 §8); the database holds only their metadata.
    mkdir -p "$out/refdata" && cp -r "$ROOT/refdata/templates" "$out/refdata/"
  fi
  find "$out" -name '__pycache__' -prune -exec rm -rf {} +
  # Ship Python's compiled files. Lambda's code folder is read-only, so without them every new instance compiled the
  # whole app again before its first answer, more than half of its start-up time. unchecked-hash: Python uses them
  # whatever file times the zip carries. The compiled files only count for the Python that made them, so check that too.
  python3 -m compileall -q -j 0 --invalidation-mode unchecked-hash -s "$out" -p /var/task "$out"
  if ! ls "$out/$name"/__pycache__/*.cpython-315.pyc >/dev/null 2>&1; then
    echo "build/$name has no Python 3.15 compiled files: run this script with Python 3.15, the Lambda runtime." >&2
    exit 1
  fi
  (cd "$out" && python3 -c "import shutil; shutil.make_archive('$out', 'zip', '.')")
  size=$(wc -c < "$out.zip")
  echo "built build/$name.zip: $size bytes"
  # Lambda takes a zip of at most 50 MB uploaded directly (our deploy does that). Fail well before it (issue #558).
  if [ "$size" -gt "$MAX_ZIP_BYTES" ]; then
    echo "build/$name.zip is $size bytes, over the budget of $MAX_ZIP_BYTES (Lambda's direct-upload limit is 50 MB)." >&2
    echo "Find what grew (python3 -m zipfile -l build/$name.zip) before raising the budget." >&2
    exit 1
  fi
}

if [ "${1:-all}" = all ]; then
  for t in "${TARGETS[@]}"; do build "$t"; done
else
  build "$1"
fi
