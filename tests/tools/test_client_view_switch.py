"""The client view for accountants ships off (D-135, issue #598), and outside a test only the demo flag turns it on.

Read as text and YAML, like test_demo_finalize_switch: no database needed."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
KEY = "workspace.clients.enabled"


def test_it_shipped_off_and_is_on_only_from_the_date_pankaj_approved_it():
    """Pankaj turned it on in production on 2026-12-14 (#715): a dated "true" row, the "false" row kept as history."""
    rows = yaml.safe_load((ROOT / "refdata/values/workspace.yaml").read_text())
    assert [(str(r["valid_from"]), r["value"]) for r in rows if r["key"] == KEY] == [("2017-07-01", "false"), ("2026-12-15", "true")]


def test_the_demo_turns_it_on_only_with_the_flag():
    sh = (ROOT / "demo.sh").read_text()
    assert sh.count("enable-ca-workspace.sql") == 1 and sh.count("seed_ca.py") == 1
    block = re.search(r'if \[ "\$CA_WORKSPACE" = 1 \]; then(.*?)\n    fi', sh, re.S)
    assert block and "enable-ca-workspace.sql" in block.group(1) and "seed_ca.py" in block.group(1)
    assert "CA_WORKSPACE=0" in sh
    ps = (ROOT / "demo.ps1").read_text()
    assert re.search(r"if \(\$CaWorkspace\) \{[^}]*enable-ca-workspace\.sql", ps, re.S)
    compose = (ROOT / "docker-compose.demo.yml").read_text()
    assert KEY not in compose and "seed_ca" not in compose


def test_no_deployed_config_can_turn_it_on():
    scanned = [*(ROOT / "infra").rglob("*"), *(ROOT / ".github").rglob("*")]
    hits = [str(p.relative_to(ROOT)) for p in scanned if p.is_file() and p.suffix in {".tf", ".tfvars", ".yml", ".yaml", ".json", ".sh"}
            and KEY in p.read_text(errors="ignore")]  # fmt: skip
    assert not hits, hits
