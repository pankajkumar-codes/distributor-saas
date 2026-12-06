"""Payments ship off, and the only way to turn them on outside a test is the demo flag (#599, D-137).

Read as text and YAML, like test_demo_finalize_switch: no database needed."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
KEY = "payments.enabled"


def test_the_shipped_default_is_off():
    rows = yaml.safe_load((ROOT / "refdata/values/payments.yaml").read_text())
    assert [r["value"] for r in rows if r["key"] == KEY] == ["false"], "payments ship off until Pankaj turns them on"


def test_the_demo_turns_it_on_only_with_the_flag():
    sh = (ROOT / "demo.sh").read_text()
    assert sh.count("enable-payments.sql") == 1 and "PAYMENTS=0" in sh
    block = re.search(r'if \[ "\$PAYMENTS" = 1 \]; then(.*?)\n    fi', sh, re.S)
    assert block and "enable-payments.sql" in block.group(1), "the SQL must run only inside the --payments branch"
    ps = (ROOT / "demo.ps1").read_text()
    assert re.search(r"if \(\$Payments\) \{[^}]*enable-payments\.sql", ps, re.S)
    sql = (ROOT / "demo" / "enable-payments.sql").read_text()
    assert f"where key = '{KEY}'" in sql
    compose = (ROOT / "docker-compose.demo.yml").read_text()
    assert KEY not in compose


def test_no_deployed_config_can_turn_it_on():
    for p in [*(ROOT / "infra").rglob("*"), *(ROOT / ".github").rglob("*")]:
        if p.is_file() and p.suffix in {".tf", ".tfvars", ".yml", ".yaml", ".json", ".sh"}:
            assert KEY not in p.read_text(), p
