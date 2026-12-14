"""business's part of "Download all your data" (issue #699): the profile and its settings.

Read under the caller's tenant transaction, so row-level security keeps it to the bound business.
Logo and signature images are left out of the CSVs (binary); their size and checksum stay.
"""

from platform_common.data_export import Table, dump

_IMAGE = frozenset({"image"})


def export_tables(tx) -> list[Table]:
    def d(table: str, order_by: str, omit: frozenset[str] = frozenset()) -> Table:
        return dump(tx, table, folder="business", order_by=order_by, omit=omit)

    return [
        d("business.profiles", "business_id"),
        d("business.filing_frequency_history", "effective_from, id"),
        d("business.turnover_bands", "fy"),
        d("business.series_settings", "kind"),
        d("business.marketplace_channels", "marketplace"),
        d("business.marketplace_settings", "created_at, id"),
        d("business.logos", "created_at, id", _IMAGE),
        d("business.signatures", "created_at, id", _IMAGE),
    ]
