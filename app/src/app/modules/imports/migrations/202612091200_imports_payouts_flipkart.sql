-- Marketplace payout files, part 3 (#650, docs/PAYOUTS.md): Flipkart's settled-transactions report. Forward-only and
-- additive: the marketplace and report checks are widened and payout lines get Flipkart's Order ID (a Flipkart line is
-- one order item, and several items share one order). No row changes.
alter table imports.payout_files drop constraint payout_files_marketplace_check;
alter table imports.payout_files
    add constraint payout_files_marketplace_check check (marketplace in ('meesho', 'flipkart'));
alter table imports.payout_files drop constraint payout_files_report_check;
alter table imports.payout_files
    add constraint payout_files_report_check check (report in ('payments_to_date', 'settled_transactions'));
alter table imports.payout_lines drop constraint payout_lines_marketplace_check;
alter table imports.payout_lines
    add constraint payout_lines_marketplace_check check (marketplace in ('meesho', 'flipkart'));
alter table imports.payout_lines add column order_id varchar(40);
