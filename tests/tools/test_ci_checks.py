"""AC-13: each LLD-0 §7 check fails on its planted fixture (tests/ci_fixtures/) and
passes on the repository."""

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "ci_fixtures"
sys.path.insert(0, str(ROOT / "migrator"))

from migrator import checks  # noqa: E402


def _script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "ci_checks" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tax_literals = _script("tax_literals")
sql_boundaries = _script("sql_boundaries")


def repo_migrations():
    return sorted([*ROOT.glob("app/src/app/modules/*/migrations/*.sql"),
                   *ROOT.glob("libs/platform_common/migrations/*.sql")])


def test_migration_checks_fail_on_the_planted_files():
    rules = [f.rule for f in checks.check(sorted((FIXTURES / "migrations").rglob("*.sql")))]
    for expected in ("business date in SQL", "view without security_invoker", "table without ENABLE and FORCE",
                     "table without FORCE", "NO FORCE ROW LEVEL SECURITY not forced again", "name must be",
                     "two files share the prefix"):
        assert any(r.startswith(expected) for r in rules), expected


def test_migration_checks_pass_on_the_repository():
    assert checks.check(repo_migrations()) == []


def test_a_global_table_needs_a_reason(tmp_path):
    (tmp_path / "g.yaml").write_text("refdata.values: ''\n")
    with pytest.raises(ValueError, match="needs a reason"):
        checks.global_tables(tmp_path / "g.yaml")


def test_tax_literals_fail_on_the_planted_file():
    found = {(f.what, f.value) for f in tax_literals.check(FIXTURES / "tax_literals", allowed=set())}
    assert found == {("Decimal literal", "0.18"), ("numeric literal", "250000"),
                     ("date literal", "2025, 9, 22"), ("date string", "2017-07-01")}


def test_tax_literals_pass_on_the_repository_and_every_allowlist_entry_is_used():
    allowed = tax_literals.allowlist()
    assert tax_literals.check(ROOT, allowed) == []
    raw = {(f.path, f.value) for f in tax_literals.check(ROOT, allowed=set())}
    assert allowed <= raw, f"stale allowlist entries: {sorted(allowed - raw)}"


def test_sql_boundaries_fail_on_a_direct_table_read_only():
    found = sql_boundaries.check(FIXTURES / "sql_boundaries")
    assert [f.reference for f in found] == ["sales.invoices"]


def test_sql_boundaries_pass_on_the_repository():
    assert sql_boundaries.check(ROOT) == []


@pytest.mark.skipif(not shutil.which("ruff"), reason="ruff not installed")
def test_the_clock_rule_fails_on_the_planted_file(tmp_path):
    # tests/** is exempt from TID251, so check a copy outside it with the repo's config.
    target = tmp_path / "business.py"
    shutil.copy(FIXTURES / "clock" / "business.py", target)
    out = subprocess.run(["ruff", "check", "--config", str(ROOT / "ruff.toml"), "--output-format", "concise",
                          str(target)], capture_output=True, text=True)
    assert out.returncode == 1
    assert out.stdout.count("TID251") == 4


india_only = _script("india_only")


def test_india_only_fails_on_the_planted_file_and_passes_on_the_clean_one():
    root = FIXTURES / "india_only"
    found = {what for _, _, what in india_only.check(root, ["planted.tf"], allowed={})}
    assert found == {"region eu-west-1 is outside India", "multi-region key", "S3 replication",
                     "cross-region or global inference profile"}
    assert india_only.check(root, ["clean.tf"], allowed={}) == []


def test_india_only_allows_a_named_exception_only_for_that_file_and_region():
    root = FIXTURES / "india_only"
    allowed = {("planted.tf", "eu-west-1"): "test"}
    assert "region eu-west-1 is outside India" not in {w for _, _, w in india_only.check(root, ["planted.tf"], allowed=allowed)}
    assert any(w.startswith("region") for _, _, w in india_only.check(root, ["planted.tf"], allowed={("other.tf", "eu-west-1"): "x"}))


def test_india_only_passes_on_the_repository():
    names = india_only.tracked()
    assert names and india_only.check(ROOT, names) == []
    assert india_only.unused_allowances(ROOT, names) == []


def test_every_function_role_is_refused_calls_outside_india():
    """D-094: the function module attaches a Deny on aws:RequestedRegion for anything but the two Indian regions."""
    text = (ROOT / "infra" / "modules" / "function" / "main.tf").read_text()
    assert 'resource "aws_iam_role_policy" "india_only"' in text
    assert '"aws:RequestedRegion" = ["ap-south-1", "ap-south-2"]' in text
    assert 'Effect = "Deny"' in text


python_pins = _script("python_pins")


def test_python_pins_pass_on_the_repository():
    assert python_pins.problems() == []
    assert "fastapi" in " ".join(python_pins.runtime_requirements())


def test_python_pins_refuse_a_range_and_a_mismatch(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "libs/platform_common").mkdir(parents=True)
    (tmp_path / "migrator").mkdir()
    (tmp_path / "app/pyproject.toml").write_text(
        '[project]\ndependencies = ["fastapi>=0.121", "sqlalchemy==2.1.9"]\n'
        '[project.optional-dependencies]\ndev = ["pytest"]\n')
    (tmp_path / "libs/platform_common/pyproject.toml").write_text('[project]\ndependencies = ["sqlalchemy==2.0.0"]\n')
    (tmp_path / "migrator/requirements.txt").write_text("# comment\nPyYAML==6.0.4\n")
    bad = python_pins.problems(tmp_path)
    assert any("fastapi>=0.121" in b for b in bad)
    assert any("'pytest'" in b for b in bad)
    assert any("sqlalchemy==2.0.0" in b for b in bad)
    assert len(bad) == 3


pip_audit = _script("pip_audit")


def test_pip_audit_ignore_file_on_the_repository_is_valid():
    ids, problems = pip_audit.load_ignores()
    assert problems == []


def test_pip_audit_ignores_need_a_reason_and_a_live_expiry(tmp_path):
    from datetime import date

    f = tmp_path / "ignore.yaml"
    f.write_text(
        "- {id: GHSA-ok, package: a, reason: no fix yet, expires: 2026-12-31}\n"
        "- {id: GHSA-old, package: b, reason: no fix yet, expires: 2026-11-01}\n"
        "- {id: GHSA-noreason, package: c, reason: '', expires: 2026-12-31}\n"
        "- {id: GHSA-far, package: d, reason: no fix yet, expires: 2027-12-31}\n"
        "- {id: GHSA-baddate, package: e, reason: no fix yet, expires: soon}\n"
    )
    ids, problems = pip_audit.load_ignores(f, today=date(2026, 11, 28))
    assert ids == ["GHSA-ok"]
    assert len(problems) == 4
    assert any("expired on 2026-11-01" in p for p in problems)


class _Done:
    def __init__(self, code):
        self.returncode = code


def test_pip_audit_retries_only_when_there_is_no_report():
    calls, waits = [], []

    def flaky(args):
        calls.append(args)
        if len(calls) == 3:  # the third try reaches PyPI and reports one finding
            out = args[args.index("-o") + 1]
            Path(out).write_text('{"dependencies": [{"name": "x", "version": "1", "vulns": [{"id": "PYSEC-1"}]}]}')
            return _Done(1)
        return _Done(1)  # no report: network trouble

    code, report = pip_audit.run_with_retries(["-r", "req.txt"], runner=flaky, sleep=waits.append)
    assert (code, len(calls), waits) == (1, 3, [15, 45])
    assert pip_audit.findings(report) == ["x 1: PYSEC-1 (fixed in: no fixed version yet)"]


def test_pip_audit_gives_up_after_three_tries_without_a_report():
    code, report = pip_audit.run_with_retries([], runner=lambda args: _Done(2), sleep=lambda s: None)
    assert (code, report) == (2, None)


def test_pip_audit_retries_a_report_cut_short():
    calls = []

    def cut_then_whole(args):
        calls.append(args)
        out = Path(args[args.index("-o") + 1])
        out.write_text('{"dependencies": [' if len(calls) == 1 else '{"dependencies": []}')
        return _Done(1 if len(calls) == 1 else 0)

    code, report = pip_audit.run_with_retries([], runner=cut_then_whole, sleep=lambda s: None)
    assert (code, report, len(calls)) == (0, {"dependencies": []}, 2)


def test_pip_audit_retries_a_failed_run_with_no_finding():
    calls = []

    def skipped_then_clean(args):
        calls.append(args)
        Path(args[args.index("-o") + 1]).write_text('{"dependencies": [{"name": "x", "version": "1", "skip_reason": "net"}]}')
        return _Done(1 if len(calls) == 1 else 0)

    code, report = pip_audit.run_with_retries([], runner=skipped_then_clean, sleep=lambda s: None)
    assert (code, len(calls)) == (0, 2)


# API Gateway routes (#663): an ANY route swallows the browser's CORS preflight.
api_routes = _script("api_routes")
_TF = 'public_methods = ["GET", "POST"]\nauthenticated_methods = ["GET", "POST", "PUT", "PATCH", "DELETE"]\n'
_SPEC = {"paths": {"/api/v1/auth/signup": {"post": {}}, "/api/v1/b/{id}": {"get": {}, "patch": {}}}}


def test_api_routes_pass_on_the_repository():
    assert api_routes.main(["api_routes"]) == 0


def test_api_routes_pass_when_every_method_has_a_route():
    assert api_routes.problems(_TF, _SPEC) == []


def test_api_routes_fail_on_an_any_route():
    found = api_routes.problems(_TF + 'route_key = "ANY /api/{proxy+}"\n', _SPEC)
    assert any("ANY /api/{proxy+}" in f for f in found)


def test_api_routes_fail_on_a_method_without_a_route():
    found = api_routes.problems(_TF.replace('"PATCH", ', ""), _SPEC)
    assert found == ["PATCH /api/v1/b/{id} has no API Gateway route"]


def test_api_routes_fail_on_options_in_a_method_list():
    found = api_routes.problems(_TF.replace('["GET", "POST"]', '["GET", "POST", "OPTIONS"]'), _SPEC)
    assert any("OPTIONS" in f for f in found)
