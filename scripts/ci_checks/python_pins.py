"""Every Python dependency the app ships with is pinned to one exact version (security audit item 20).

Checks app/pyproject.toml (runtime and dev), libs/platform_common/pyproject.toml and
migrator/requirements.txt: each entry must be `name==version` (extras allowed), and a
package named in more than one place must have the same version everywhere. The renderer
has its own hashed lock (renderer/requirements.txt, scripts/renderer_lock.py) and is not
checked here.

    python scripts/ci_checks/python_pins.py               # check; exit 1 on any loose pin
    python scripts/ci_checks/python_pins.py --requirements # print the runtime set for pip-audit

Transitive dependencies are resolved by pip at install time; pip-audit checks that
resolved set in CI, and Dependabot proposes upgrades to the pins.
"""

import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PIN = re.compile(r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[A-Za-z0-9_,.-]+\])?==(?P<version>[A-Za-z0-9.+!-]+)$")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def sources(root: Path = ROOT) -> list[tuple[str, str, bool]]:
    """(where, requirement, is_runtime) for every dependency checked."""
    out: list[tuple[str, str, bool]] = []
    app = tomllib.loads((root / "app/pyproject.toml").read_text())["project"]
    out += [("app/pyproject.toml", r, True) for r in app["dependencies"]]
    for group, reqs in app.get("optional-dependencies", {}).items():
        out += [(f"app/pyproject.toml [{group}]", r, False) for r in reqs]
    lib = tomllib.loads((root / "libs/platform_common/pyproject.toml").read_text())["project"]
    out += [("libs/platform_common/pyproject.toml", r, True) for r in lib["dependencies"]]
    for group, reqs in lib.get("optional-dependencies", {}).items():
        out += [(f"libs/platform_common/pyproject.toml [{group}]", r, True) for r in reqs]
    for line in (root / "migrator/requirements.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            out.append(("migrator/requirements.txt", line, True))
    return out


def problems(root: Path = ROOT) -> list[str]:
    bad: list[str] = []
    seen: dict[str, tuple[str, str]] = {}
    for where, req in ((w, r) for w, r, _ in sources(root)):
        m = PIN.match(req.replace(" ", ""))
        if not m:
            bad.append(f"{where}: {req!r} is not pinned to one exact version (name==version)")
            continue
        name, version = _norm(m["name"]), m["version"]
        if name in seen and seen[name][1] != version:
            bad.append(f"{where}: {name}=={version}, but {seen[name][0]} pins {name}=={seen[name][1]}")
        seen.setdefault(name, (where, version))
    return bad


def runtime_requirements(root: Path = ROOT) -> list[str]:
    reqs: dict[str, str] = {}
    for _, req, runtime in sources(root):
        m = PIN.match(req.replace(" ", ""))
        if runtime and m:
            reqs.setdefault(_norm(m["name"]), req.replace(" ", ""))
    return sorted(reqs.values())


def main(argv: list[str]) -> int:
    if "--requirements" in argv:
        print("\n".join(runtime_requirements()))
        return 0
    bad = problems()
    for line in bad:
        print(line, file=sys.stderr)
    if bad:
        print("Pin each one exactly; Dependabot proposes upgrades (.github/dependabot.yml).", file=sys.stderr)
        return 1
    print(f"{len(sources())} Python dependencies, all pinned exactly")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
