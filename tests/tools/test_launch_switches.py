"""The production switches for the test launch (D-131), read as text and YAML like test_demo_finalize_switch: no
database or AWS needed.

The paid PDF reader and the GSTIN lookup ship off, and nothing in the deployed stack sets a demo, debug or
fake-provider switch. Turning any of them on in production is a separate approved change, not a side effect of
deploying. Invoice issuing and live numbers are on from 2026-12-14 by such a change (D-154, #690)."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
INFRA = "\n".join(p.read_text() for p in sorted((ROOT / "infra").rglob("*.tf")) if "envs/emulator" not in str(p))
DEPLOY = (ROOT / ".github/workflows/deploy.yml").read_text()


def _refdata(area: str, key: str) -> list[str]:
    rows = yaml.safe_load((ROOT / f"refdata/values/{area}.yaml").read_text())
    return [r["value"] for r in rows if r["key"] == key]


def _history(area: str, key: str) -> list[tuple[str, str]]:
    rows = yaml.safe_load((ROOT / f"refdata/values/{area}.yaml").read_text())
    return [(str(r["valid_from"]), r["value"]) for r in rows if r["key"] == key]


# Pankaj asked on 2026-12-14 to turn on every built feature that was still off (#715): a dated "true" row each, the
# "false" row kept as the history.
SWITCHED_ON = "2026-12-15"


def test_live_numbering_is_on_only_from_the_date_pankaj_approved_it():
    """Pankaj approved production on 2026-12-14 (D-154, #690): a dated row, with the off row kept as history.
    Nothing in the deployed stack sets the switch another way."""
    rows = yaml.safe_load((ROOT / "refdata/values/sales.yaml").read_text())
    history = [(str(r["valid_from"]), r["value"]) for r in rows if r["key"] == "sales.finalize.live"]
    assert history == [("2026-11-09", "false"), ("2026-12-14", "true")]
    assert "sales.finalize" not in INFRA and "sales.finalize" not in DEPLOY


def test_the_paid_pdf_reader_ships_off():
    assert _refdata("imports", "imports.pdf.bedrock_enabled") == ["false"]  # D-077


def test_the_invoice_signature_is_on_only_from_the_date_pankaj_approved_it():
    """#601, D-138: shipped off; on in production from #715. The demo flag --signature still turns it on locally."""
    assert _history("invoice", "invoice.signature.enabled") == [("2017-07-01", "false"), (SWITCHED_ON, "true")]
    sh = (ROOT / "demo.sh").read_text()
    block = re.search(r'if \[ "\$SIGNATURE" = 1 \]; then(.*?)\n    fi', sh, re.S)
    assert sh.count("enable-signature.sql") == 1 and block and "enable-signature.sql" in block.group(1)
    assert re.search(r"if \(\$Signature\) \{[^}]*enable-signature\.sql", (ROOT / "demo.ps1").read_text(), re.S)
    assert "invoice.signature" not in INFRA and "invoice.signature" not in DEPLOY


def test_the_invoice_logo_is_on_only_from_the_date_pankaj_approved_it():
    """#613, D-142: shipped off; on in production from #715. The demo flag --logo still turns it on locally."""
    assert _history("invoice", "invoice.logo.enabled") == [("2017-07-01", "false"), (SWITCHED_ON, "true")]
    sh = (ROOT / "demo.sh").read_text()
    block = re.search(r'if \[ "\$LOGO" = 1 \]; then(.*?)\n    fi', sh, re.S)
    assert sh.count("enable-logo.sql") == 1 and block and "enable-logo.sql" in block.group(1)
    assert re.search(r"if \(\$Logo\) \{[^}]*enable-logo\.sql", (ROOT / "demo.ps1").read_text(), re.S)
    assert "invoice.logo" not in INFRA and "invoice.logo" not in DEPLOY


def test_the_ai_bill_reader_is_on_in_prod_with_the_india_profile_on_the_worker_only():
    """#595, D-134: on from #715. Prod sets the India in-country profile, which is on the code allowlist; only the
    worker gets BILL_READER_PROFILE, and the deploy workflow cannot set it."""
    import sys

    sys.path.insert(0, str(ROOT / "libs/platform_common"))
    from platform_common.regions import INDIA_PROFILES, bedrock_model_in_india

    assert _history("imports", "imports.purchase.ai_reader_enabled") == [("2026-12-07", "false"), (SWITCHED_ON, "true")]
    prod = (ROOT / "infra/envs/prod/main.tf").read_text()
    profile = re.search(r'bill_reader_profile\s*=\s*"([^"]+)"', prod).group(1)
    assert profile in INDIA_PROFILES and bedrock_model_in_india(profile)
    stack = (ROOT / "infra/modules/stack/main.tf").read_text()
    assert len(re.findall(r"\bBILL_READER_PROFILE\b", INFRA)) == 1 and "worker_env" in stack.split("BILL_READER_PROFILE")[0][-400:]
    assert "BILL_READER_PROFILE" not in DEPLOY
    emulator = (ROOT / "infra/envs/emulator/main.tf").read_text()
    assert "bill_reader_profile" not in emulator, "the emulator gets no reader and no bedrock-runtime endpoint"


def test_ai_reading_of_own_sales_invoices_is_on_only_from_the_date_pankaj_approved_it():
    """#732 shipped it off; Pankaj asked for every available feature on (#735). It reads with the same India profile."""
    assert _history("imports", "imports.own_invoices.ai_reader_enabled") == [("2017-07-01", "false"), (SWITCHED_ON, "true")]


def test_no_demo_debug_or_fake_switch_in_the_deployed_stack():
    for name in ("DEMO_READERS", "DEMO_AUTH_STATE_FILE", "GSTIN_LOOKUP_PROVIDER", "DEBUG"):
        assert not re.search(rf"\b{name}\b", INFRA), f"{name} must not be set by Terraform for a deployed environment"
        assert not re.search(rf"\b{name}\b", DEPLOY), f"{name} must not be set by the deploy workflow"


def test_platform_env_is_the_environment_name_never_a_debug_one():
    """auth.debug_env() is never true on Lambda, and PLATFORM_ENV is the env name (staging or prod)."""
    values = re.findall(r"PLATFORM_ENV\s*=\s*([\w.]+)", INFRA)
    assert values and set(values) == {"var.env"}, values
    for env in ("staging", "prod"):
        assert re.search(rf'env\s*=\s*"{env}"', (ROOT / f"infra/envs/{env}/main.tf").read_text())


def test_prod_keeps_deletion_protection_and_backups():
    prod = (ROOT / "infra/envs/prod/main.tf").read_text()
    assert re.search(r"deletion_protection\s*=\s*true", prod)
    database = (ROOT / "infra/modules/database/main.tf").read_text()
    retention = re.search(r'variable "backup_retention_days" \{[^}]*default\s*=\s*(\d+)', database, re.S)
    assert retention and int(retention.group(1)) >= 7, "keep automated backups (TD-22)"


def test_deploys_run_from_main_only_and_need_the_environment():
    assert "github.ref != 'refs/heads/main'" in DEPLOY
    assert "workflow_dispatch" in DEPLOY and "push:" not in DEPLOY and "pull_request" not in DEPLOY
    jobs = re.findall(r"^  (\w+):\n    (?:needs: \w+\n    )?(?:#.*\n    )?(?:if: .*\n    )?runs-on", DEPLOY, re.M)
    assert set(jobs) == {"plan", "apply"}, jobs
    assert DEPLOY.count("environment: ${{ inputs.target }}") == 2


def test_no_third_party_code_where_aws_credentials_are_minted():
    """Only GitHub's own actions, and no npx package run: both jobs can mint AWS credentials."""
    assert set(re.findall(r"uses:\s*([\w-]+)/", DEPLOY)) == {"actions"}
    assert "npx " not in DEPLOY.split("\njobs:\n", 1)[1]


def test_everything_is_hosted_on_aws_for_the_domain():
    """D-148: the site and app on CloudFront + S3, DNS in Route 53, no Cloudflare in the deploy path."""
    assert "cloudflare" not in DEPLOY.lower() and "wrangler" not in DEPLOY
    assert "cloudflare" not in INFRA.lower().replace("cloudfront", "")
    assert not (ROOT / "scripts/deploy/cloudflare").exists() and not (ROOT / "scripts/deploy/pages").exists()
    prod = (ROOT / "infra/envs/prod/main.tf").read_text()
    assert re.search(r'variable "domain" \{[^}]*default\s*=\s*"kartaa\.co\.in"', prod, re.S)
    assert "SITE_DOMAIN: kartaa.co.in" in DEPLOY and "TF_VAR_domain: kartaa.co.in" in DEPLOY
    # #745: the site's one address is www.<domain>; the bare domain only redirects there.
    assert 'web_origins              = ["https://www.${var.domain}"]' in prod
    assert 'app="https://www.$SITE_DOMAIN"' in DEPLOY
