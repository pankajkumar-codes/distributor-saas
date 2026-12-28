-- Issue #860: GSTR-1 Table 8 (nil-rated supplies) is built, so a snapshot keeps its rows like every other table's, as
-- section 'nil' (the supply type in ur_type, the value in taxable_value). Table 14 rows already had 'eco'.
--
-- Widens the CHECK only: every existing row stays valid and no data is touched.

alter table filing.snapshot_lines drop constraint snapshot_lines_section_check;
alter table filing.snapshot_lines
    add constraint snapshot_lines_section_check
    check (section in ('b2b', 'b2cl', 'b2cs', 'cdnr', 'cdnur', 'hsn_b2b', 'hsn_b2c', 'docs', 'eco', 'nil'));
