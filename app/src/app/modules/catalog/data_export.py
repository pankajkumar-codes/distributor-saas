"""catalog's part of "Download all your data" (issue #699): products, rates, customers, stock.

Read under the caller's tenant transaction, so row-level security keeps it to the bound business.
Product import runs are left out: they are working copies of files the business already has.
"""

from platform_common.data_export import Table, dump


def export_tables(tx) -> list[Table]:
    def d(table: str, order_by: str) -> Table:
        return dump(tx, table, folder="catalog", order_by=order_by)

    return [
        d("catalog.products", "created_at, id"),
        d("catalog.product_rates", "created_at, id"),
        d("catalog.product_rate_confirmations", "created_at, id"),
        d("catalog.product_rate_voids", "created_at, rate_id"),
        d("catalog.customers", "created_at, id"),
        d("catalog.stock_movements", "created_at, id"),
    ]
