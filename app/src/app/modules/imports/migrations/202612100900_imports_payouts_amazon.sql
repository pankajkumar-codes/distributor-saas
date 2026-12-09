-- Marketplace payout files, part 4 (#678, docs/PAYOUTS.md): Amazon's Date Range Transaction report. Forward-only and
-- additive: the marketplace and report checks are widened. No row changes.
alter table imports.payout_files drop constraint payout_files_marketplace_check;
alter table imports.payout_files
    add constraint payout_files_marketplace_check check (marketplace in ('meesho', 'flipkart', 'amazon'));
alter table imports.payout_files drop constraint payout_files_report_check;
alter table imports.payout_files
    add constraint payout_files_report_check check (report in ('payments_to_date', 'settled_transactions',
                                                               'transactions'));
alter table imports.payout_lines drop constraint payout_lines_marketplace_check;
alter table imports.payout_lines
    add constraint payout_lines_marketplace_check check (marketplace in ('meesho', 'flipkart', 'amazon'));
