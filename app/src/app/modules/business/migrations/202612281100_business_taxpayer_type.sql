-- #869: the business's GST registration type. Kartaa prepares invoices and returns for a regular taxpayer only: a
-- composition taxpayer may not collect tax (CGST Act s.10(4)), issues a bill of supply (rule 49) and files CMP-08 and
-- GSTR-4, not GSTR-1 or GSTR-3B; a casual or non-resident taxable person files on another basis too. Null means not
-- asked yet (every business that signed up before this): such a business keeps working as today and is asked on its
-- next visit. Additive and nullable: RLS and grants on business.profiles stay as they are. A change goes through
-- PATCH /profile (taxpayer_type).
alter table business.profiles
    add column taxpayer_type text
        constraint profiles_taxpayer_type_check
            check (taxpayer_type in ('regular', 'composition', 'casual', 'non_resident', 'other'));
