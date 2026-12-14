"""filing's part of "Download all your data" (issue #699): returns, what was filed, and the files made.

Read under the caller's tenant transaction, so row-level security keeps it to the bound business.
Every GSTR-1 / IFF file and every period workbook the business has produced is copied into the ZIP.
"""

from sqlalchemy import text

from platform_common.data_export import File, Table, dump, safe_name


def export_tables(tx) -> list[Table]:
    def d(table: str, order_by: str) -> Table:
        return dump(tx, table, folder="returns", order_by=order_by)

    return [
        d("filing.return_instances", "period_start, form, id"),
        d("filing.instance_events", "at, id"),
        d("filing.return_snapshots", "created_at, id"),
        d("filing.snapshot_lines", "snapshot_id, file_part, section, row_no"),
        d("filing.snapshot_members", "snapshot_id, source_kind, source_id"),
        d("filing.check_acceptances", "accepted_at, id"),
        d("filing.snapshot_acceptances", "snapshot_id, acceptance_id"),
        d("filing.export_files", "snapshot_id, part_no"),
        d("filing.period_confirmations", "created_at, id"),
        d("filing.period_exports", "created_at, id"),
        d("filing.period_export_files", "export_id, name"),
        d("filing.table13_confirmations", "created_at, id"),
        d("filing.table13_rows", "confirmation_id, row_no"),
        d("filing.worksheet_versions", "built_at, id"),
        d("filing.worksheet_entries", "changed_at, id"),
        d("filing.annual_return_events", "gstin, fy, seq"),
        d("filing.annual_file_events", "gstin, fy, at, id"),
    ]


def export_files(tx) -> list[File]:
    """The return files themselves: returns/files/<form>-<period>-v<version>-part<n>.<ext>."""
    files: list[File] = []
    for r in tx.execute(text(
        "select f.object_key, f.part_no, s.version, i.form, i.return_period"
        " from filing.export_files f join filing.return_snapshots s on s.id = f.snapshot_id"
        " join filing.return_instances i on i.id = s.instance_id order by i.period_start, i.form, s.version, f.part_no"
    )):
        ext = r.object_key.rsplit(".", 1)[-1] if "." in r.object_key.rsplit("/", 1)[-1] else "json"
        name = safe_name(f"{r.form}-{r.return_period}-v{r.version}-part{r.part_no}.{ext}", "return-file")
        files.append(File(f"returns/files/{name}", r.object_key))
    for r in tx.execute(text(
        "select f.object_key, f.name, e.kind, e.period_start, e.created_at"
        " from filing.period_export_files f join filing.period_exports e on e.id = f.export_id order by e.created_at, f.name"
    )):
        ext = r.object_key.rsplit(".", 1)[-1] if "." in r.object_key.rsplit("/", 1)[-1] else "xlsx"
        stamp = f"{r.created_at:%Y%m%d-%H%M%S}"
        name = safe_name(f"{r.kind}-{r.period_start:%Y-%m}-{r.name}-{stamp}.{ext}", "period-file")
        files.append(File(f"returns/period-files/{name}", r.object_key))
    return files
