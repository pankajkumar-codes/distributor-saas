"""The "Download all your data" ZIPs (issue #699) are kept as long as the app says they are: the storage
area exists, its S3 lifecycle rule expires it, and the number of days equals refdata account.data_export.keep_days."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
STORAGE = (ROOT / "infra/modules/storage/main.tf").read_text()
PLATFORM = (ROOT / "libs/platform_common/platform_common/storage.py").read_text()
REFDATA = yaml.safe_load((ROOT / "refdata/values/account.yaml").read_text())


def test_the_area_exists_and_s3_expires_it_after_keep_days():
    keep = next(r["value"] for r in REFDATA if r["key"] == "account.data_export.keep_days")
    m = re.search(r'^\s*"data-exports"\s*=\s*\{\s*expire_days\s*=\s*(\d+),', STORAGE, re.M)
    assert m and m.group(1) == keep
    assert '"data-exports"' in re.search(r"^AREAS = frozenset\(\{(.*)\}\)$", PLATFORM, re.M).group(1)


def test_the_switch_ships_off():
    rows = [r for r in REFDATA if r["key"] == "account.data_export.enabled"]
    assert rows and all(r["value"] == "false" for r in rows)
