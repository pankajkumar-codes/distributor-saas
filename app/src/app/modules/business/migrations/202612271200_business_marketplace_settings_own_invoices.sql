-- Issue #852: the seller's own sales invoices read from PDF often print no unit, and the GST return needs one from the
-- portal's list. The seller chooses one default unit for those lines, kept like the marketplaces' default units: one more
-- allowed value, 'own_invoices', in business.marketplace_settings (the same value business.marketplace_channels already
-- allows, 202611121500). The column keeps its name.
--
-- Widens the CHECK only: every existing row stays valid and no data is touched.

alter table business.marketplace_settings drop constraint marketplace_settings_marketplace_check;
alter table business.marketplace_settings
    add constraint marketplace_settings_marketplace_check
    check (marketplace in ('amazon', 'flipkart', 'meesho', 'own_invoices'));
