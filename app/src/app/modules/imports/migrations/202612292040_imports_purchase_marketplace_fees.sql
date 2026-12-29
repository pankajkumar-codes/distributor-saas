-- #962, D-226: Purchase invoices gets a third section, "marketplace_fees": a marketplace's invoices for its own fees
-- (Amazon Seller Services, Meesho). Like "business_use" it adds no product and no stock; its bills count in the
-- GSTR-2B check and the GSTR-3B worksheet exactly as setup and business-use bills do.
--
-- Each purpose check is replaced, under the same name, by one that also allows the new value. Every value the old
-- checks allowed is still allowed, so no row changes and the old code keeps working against it during the deploy.
-- The lines' shape rule treats a marketplace-fee line like a business-use line: no product, nothing created.
alter table imports.purchase_files
    drop constraint purchase_files_purpose_check,
    add constraint purchase_files_purpose_check check (purpose in ('resale', 'business_use', 'marketplace_fees'));

alter table imports.purchase_reviews
    drop constraint purchase_reviews_purpose_check,
    add constraint purchase_reviews_purpose_check check (purpose in ('resale', 'business_use', 'marketplace_fees'));

alter table imports.purchase_review_lines
    drop constraint purchase_review_lines_purpose_check,
    add constraint purchase_review_lines_purpose_check check (purpose in ('resale', 'business_use', 'marketplace_fees')),
    drop constraint purchase_review_lines_purpose_shape,
    add constraint purchase_review_lines_purpose_shape check (
        (purpose = 'resale' and product_id is not null and hsn is not null and quantity is not null)
        or (purpose in ('business_use', 'marketplace_fees') and product_id is null and not created_product));

alter table imports.purchase_notes
    drop constraint purchase_notes_purpose_check,
    add constraint purchase_notes_purpose_check check (purpose in ('resale', 'business_use', 'marketplace_fees'));
