import type { Features } from "../../auth/useFeatures";

/**
 * Everything the Help page says (#615), as plain data so it reads and reviews like a document. Written for a shop owner
 * who is not an accountant: short steps, the screens' own labels, and only what the app does today. No tax advice
 * beyond the app's own rules. An answer with `show` appears only while that server switch is on (`features` of
 * GET /me/businesses); a switch the page can't read counts as off. A `to` path is inside the business (/b/{id}...)
 * and becomes a link only when the page knows the business.
 */
export type HelpLink = { label: string; to: string };
export type HelpStep = { title: string; text: string; link?: HelpLink };
export type HelpAnswer = { id: string; q: string; a: string[]; link?: HelpLink; show?: (f: Features) => boolean };
export type HelpGroup = { title: string; answers: HelpAnswer[] };

export const HELP_INTRO =
  "Kartaa prepares your GST return files and walks you through each step. You file on the GST portal yourself, with your own login.";

export const FILING_STEPS: HelpStep[] = [
  {
    title: "Add your sales",
    text: "Make your invoices in Kartaa, or upload the ones you made elsewhere on Upload your reports: an Excel sheet of your invoices, the invoice PDFs, or both. Add your marketplace reports there too.",
    link: { label: "Upload your reports", to: "/uploads" },
  },
  {
    title: "Decide any held rows",
    text: "If we can't use a row as the file states it, we hold it and tell you why. Decide each one, then add the file to your returns. Your file itself is never changed.",
  },
  {
    title: "Open your return",
    text: "Your GST filing lists each return with its due date. Open the GSTR-1 for the month, or the quarter if you file quarterly.",
    link: { label: "Your GST filing", to: "/filing" },
  },
  {
    title: "Fix the checks",
    text: "The Fix the checks step lists anything to look at. Some things you fill in right there, such as the unit for marketplace sales. Some must be fixed in your uploads or invoices. Others you can accept with a short reason, which is kept with the return.",
  },
  {
    title: "Confirm documents issued",
    text: "If the return shows a Documents issued step (Table 13), check its rows and confirm them.",
  },
  {
    title: "Make the file",
    text: "On the Make the file step, make the file for the GST portal and download it. Keep it somewhere you can find it.",
  },
  {
    title: "Upload it on the GST portal",
    text: "Press Open the upload guide and follow it. Sign in at gst.gov.in with your own login, upload the file, wait for the portal to read it, and compare its counts and totals with Kartaa's. Then file with your DSC or EVC. Uploading does not file the return: only you can file it.",
  },
  {
    title: "Mark it as filed",
    text: "Come back to the return, enter the date you filed and the ARN the portal gave you, and press Mark as filed and lock. New invoices dated in that period are then refused.",
  },
  {
    title: "Do your GSTR-3B",
    text: "Open the GSTR-3B worksheet. It shows figures from your GSTR-1 and your purchase bills, and boxes you type in yourself. The portal fills your sales tax from your GSTR-1 and won't let you change it in GSTR-3B; if it is wrong, correct it through GSTR-1A before you file GSTR-3B. Enter your input tax credit, save the Tax Liability Breakup on the payment page, pay any tax due there, and file it. We never work out interest or late fee.",
  },
];

export const HELP_GROUPS: HelpGroup[] = [
  {
    title: "Filing",
    answers: [
      {
        id: "do-you-file",
        q: "Does Kartaa file my return for me?",
        a: ["No. Kartaa makes the file and shows you how to upload it. You upload it and file the return on the GST portal yourself."],
      },
      {
        id: "portal-password",
        q: "Will Kartaa ask for my GST portal password?",
        a: ["Never. You sign in to gst.gov.in yourself. If anyone asks for your portal password in Kartaa's name, don't share it."],
      },
      {
        id: "due-dates",
        q: "When is my return due?",
        a: [
          "Your GST filing shows the due date of each return, worked out from how often you file and the state of your GSTIN.",
          "The government sometimes extends a date. Kartaa shows an extension once it has read the notification, for example GSTR-3B for September 2025 moved to 25 October 2025. When a date is close, check the GST portal as well.",
          "Some extensions cover only some districts, which Kartaa can't show. GSTR-3B for July 2025 was due on 27 August 2025 in Mumbai City, Mumbai Suburban, Thane, Raigad and Palghar only (Notification 12/2025-Central Tax).",
        ],
        link: { label: "Your GST filing", to: "/filing" },
      },
      {
        id: "frequency",
        q: "How do I change how often I file (monthly or quarterly)?",
        a: ["Go to Settings and change Filing frequency. Your due dates follow it."],
        link: { label: "Settings", to: "/settings" },
      },
      {
        id: "ca-check",
        q: "What does \"Not in this return yet\" mean?",
        a: [
          "Kartaa builds your return from the GST rules: the CGST Act and Rules and the GST portal's GSTR-1 and GSTR-3B guides. Each check names the rule it uses.",
          "A few kinds of supply are not built yet, such as exports, SEZ supplies and reverse-charge sales. The return lists them under \"Not in this return yet\" with the table they go in. Enter those on the GST portal yourself.",
        ],
      },
      {
        id: "after-filing",
        q: "I filed and then found a mistake. What now?",
        a: [
          "A filed return is locked. The owner can unlock it with a reason, for example when the portal asks you to file again. Your earlier file and ARN are kept.",
          "How to correct a return already filed on the portal is set by the portal's rules. Ask your accountant.",
        ],
      },
    ],
  },
  {
    title: "Uploads",
    answers: [
      {
        id: "which-reports",
        q: "Which reports can I upload?",
        a: [
          "Your own sales invoices: an Excel sheet, the invoice PDFs, or both.",
          "Flipkart: the Sales Report workbook for the month (Excel). Meesho: the monthly GST report (the zip from the Supplier Panel, or the Excel files in it). Amazon: the monthly Merchant Tax Report files, B2C and B2B (CSV, or a zip of them).",
          "You can also send one zip with several reports. We sort them and read them only after you check the list.",
          "Each marketplace and your own invoices have their own page. A file from a zip is listed on the page it belongs to.",
          "Press Preview invoice beside a file to look at it. Purchase bills found among your files can be added to Purchase invoices together.",
        ],
        link: { label: "Upload your reports", to: "/uploads" },
      },
      {
        id: "left-out",
        q: "Why was a file left out of my returns?",
        a: [
          "Open its page under Upload your reports and choose Left out. Every file there says why it was not used.",
          "Duplicate: the same file, or every invoice in it, was added before. The reason names the earlier file, and nothing is counted twice.",
          "Non-GST, not included: the invoice carries no GSTIN and no tax, so it does not go in your GST returns. If Kartaa can't read a scan of one, press It's a non-GST invoice.",
          "A purchase bill: it is made out to your business. Press Add to Purchases to use it there.",
        ],
        link: { label: "Upload your reports", to: "/uploads" },
      },
      {
        id: "other-platforms",
        q: "I sell on Shopify, my own website, or a quick-commerce app. How do I add those sales?",
        a: [
          "Use the own invoices Excel template on Upload your reports. Add one row for each line of each GST invoice you issued. The template's How to fill sheet shows where each Shopify order export column goes.",
          "Sales from your own online store are your own sales. No platform collects TCS on them, so they go into your return like any other invoice.",
          "When a company buys your stock and resells it, your invoice to it is a sale to a registered business. Type the GSTIN it gave you for the state the goods are delivered to.",
          "When a platform sells to customers for you and collects TCS from your payout, Kartaa can't read its report yet. Ask us or your accountant how to report those sales.",
        ],
        link: { label: "Upload your reports", to: "/uploads" },
      },
      {
        id: "amazon",
        q: "Why can't my Amazon report go into my return?",
        a: [
          "Amazon reports can be uploaded and checked, but they can't be added to a return yet. How Amazon sales go into GSTR-1 is still being confirmed.",
          "Until then, your Amazon sales are not in the file Kartaa makes. They have to reach the portal another way, so ask your accountant how to report them.",
        ],
        show: (f) => !f.amazon_returns,
      },
      {
        id: "held-rows",
        q: "What is a held row?",
        a: [
          "A row we could not use as the file states it, for example one with the HSN code missing. Open it from Upload your reports and decide: fix what is asked, or leave the row out with a note.",
          "Leaving a row out can't be undone. To bring it back, discard the file and upload it again.",
        ],
      },
      {
        id: "marketplace-settings",
        q: "Why does my return ask for Flipkart's or Amazon's GSTIN, or a unit for marketplace sales?",
        a: [
          "Flipkart's and Amazon's reports don't include their GSTIN for your state, and marketplace reports don't say the unit of what you sold. The return needs both, so Kartaa asks you once instead of guessing. If you upload Flipkart's GSTR Return Report or Amazon's Ready-to-File GSTR-1 workbook, Kartaa reads the GSTIN from it. The return links to the place to enter them, under Settings, Marketplaces you sell on.",
        ],
      },
      {
        id: "other-state-warehouse",
        q: "I registered in another state using a marketplace's warehouse. How do I add that GSTIN?",
        a: [
          "From 1 November 2026 a marketplace seller can register in another state using the marketplace's warehouse there (rule 14B). Each registration has its own GSTIN and files its own returns.",
          "Add each GSTIN as its own business in Kartaa, then upload that state's marketplace reports to it.",
        ],
      },
      {
        id: "who-uploads",
        q: "Who can upload files?",
        a: ["Only an owner or admin can upload files and decide held rows. Add people in Settings under Your team."],
      },
    ],
  },
  {
    title: "Invoices",
    answers: [
      {
        id: "practice",
        q: "What is a practice invoice?",
        a: [
          "Live numbering is off for now, so every invoice is a practice one. Practice invoices get a PR- number, are not for your customers, and never go into GST filing.",
        ],
        show: (f) => !f.live_invoices,
      },
      {
        id: "live-numbering",
        q: "How do I start making real invoices?",
        a: ["Turn on live numbering in Settings under Invoice numbering. Until you do, invoices are practice ones with a PR- number that never go into GST filing."],
        link: { label: "Invoice numbering", to: "/settings/numbering" },
        show: (f) => f.live_invoices,
      },
      {
        id: "invoicing-off",
        q: "I only need GST returns. Can I turn invoicing off?",
        a: [
          "Yes. In Settings, open Invoicing on or off and choose Don't make invoices in Kartaa. New invoice and Adjust invoice then stay greyed out.",
          "Invoices you have already issued stay, still count in your returns and can take payments. When you turn invoicing on again, your numbers carry on from where they stopped.",
        ],
        link: { label: "Invoicing", to: "/settings/invoicing" },
      },
      {
        id: "change-invoice",
        q: "Can I change an invoice after it is made?",
        a: [
          "No. An issued invoice is locked. Open it and choose Adjust invoice to make a credit note or a debit note, or to cancel it.",
          "A discount you give after the sale can go on a credit note for invoices dated from 1 November 2026. For a buyer with a GSTIN, your tax goes down only after the buyer reverses the matching input tax credit.",
        ],
      },
      {
        id: "round-off",
        q: "Can I round my invoice totals to the nearest rupee?",
        a: [
          "Yes. In Settings, open Round off and choose Round to the nearest rupee. A total of ₹100.49 becomes ₹100 and ₹100.50 becomes ₹101. The difference prints on its own Round off line, and the taxable value and GST stay exact.",
          "It is off until you turn it on, and it applies to invoices you issue after that. Invoices already issued don't change. A credit or debit note follows its invoice: if the invoice total was rounded, the note's total is rounded too.",
        ],
        link: { label: "Round off", to: "/settings/round-off" },
      },
      {
        id: "send-invoice",
        q: "How do I send an invoice to a customer?",
        a: [
          "Open the issued invoice and press Send to customer. On most phones, Share PDF opens the phone's share menu with the PDF attached: choose WhatsApp or your email, then the customer.",
          "On a computer, the PDF downloads first. WhatsApp or your email then opens with the message typed in, and you attach the PDF yourself before you press Send. Kartaa can't attach it for you.",
          "Kartaa sends nothing itself and doesn't save the customer's number or email address you type there.",
        ],
        link: { label: "Issued invoices", to: "/documents" },
      },
      {
        id: "stock",
        q: "How do I keep count of my stock?",
        a: [
          "Stock is off until you turn it on. In Settings, open Stock and choose Track stock. Then open each product from Products and enter its opening stock: the quantity you hold that day. Products then shows an In stock column.",
          "While it is on, issuing an invoice takes stock out, a credit note for returned goods brings it back, and a purchase bill for goods you sell adds it. You can also add or remove stock by hand on a product's page, with a reason. Stock never stops you making an invoice.",
          "If you turn it off, nothing changes stock and no screen shows it. If you turn it on again later, counting starts afresh: earlier entries are kept but no longer count, and you enter opening stock again.",
        ],
        link: { label: "Stock", to: "/settings/stock" },
      },
      {
        id: "product-gst-rate",
        q: "How do I set or change a product's GST rate?",
        a: [
          "Choose the rate when you add the product. The rate you choose goes on your invoices and GST returns, so check it if you are not sure.",
          "When a rate changes, open the product and add the new rate with the date it applies from. Older rates stay in the product's GST rate history, with where each came from and when it was added.",
        ],
        link: { label: "Products", to: "/products" },
      },
      {
        id: "payments",
        q: "How do I record a payment or remind a customer?",
        a: [
          "Open the invoice and press Record payment. Money owed lists who owes you and for how long.",
          "Send a reminder on WhatsApp opens WhatsApp with a message ready. Kartaa sends nothing itself: you press Send.",
          "Add your UPI ID, your bank details, or both in Settings under UPI QR and bank details. Invoices you issue from then on print what you added.",
        ],
        link: { label: "Money owed", to: "/receivables" },
        show: (f) => f.payments,
      },
      {
        id: "signature",
        q: "Can I add my signature to invoices?",
        a: [
          "Yes. In Settings, open Invoice signature and draw it or upload a picture. Use a clear photo of your signature on white paper. It prints in the Authorised Signatory box of invoices you issue after that. Invoices already issued don't change.",
          "It is a picture of your signature, not a digital signature.",
        ],
        link: { label: "Invoice signature", to: "/settings/signature" },
        show: (f) => f.signature,
      },
    ],
  },
  {
    title: "Purchases",
    answers: [
      {
        id: "bill-photo",
        q: "Can Kartaa read a photo of a purchase bill?",
        a: [
          "Yes. On Purchase invoices, press Take a photo of the bill. AI reads it and fills in the form, marked \"Read by AI: check it\".",
          "Check every line against the bill before you confirm. Nothing is saved until you do.",
        ],
        link: { label: "Purchase invoices", to: "/purchases" },
        show: (f) => f.bill_reader,
      },
      {
        id: "gstr2b",
        q: "How do I check my purchase bills against GSTR-2B?",
        a: [
          "On Purchase invoices, press Match with GSTR-2B and upload the GSTR-2B JSON file you download from the GST portal. You see which of your bills your suppliers reported, and a suggested action for the portal's IMS.",
          "Kartaa changes nothing on the portal. You take the action there yourself.",
        ],
        link: { label: "Purchase invoices", to: "/purchases" },
        show: (f) => f.gstr2b,
      },
      {
        id: "rcm-unregistered",
        q: "I buy from suppliers without a GSTIN and pay tax under reverse charge. Does that need an e-invoice?",
        a: [
          "From 1 January 2027, yes, if your business must make e-invoices: the self-invoice you make for that purchase, and for services you import, needs an IRN from the e-invoice portal (Notification 04/2026-Central Tax).",
          "Kartaa records purchase bills from suppliers with a GSTIN only, and does not make e-invoices. Make these on the e-invoice portal or with your accountant.",
          "From 1 November 2026, buying used cooking oil, plastic scrap, tyre scrap or e-waste from someone without a GSTIN is under reverse charge: you pay the tax (Notification 04/2026-Central Tax (Rate)).",
        ],
      },
    ],
  },
  {
    title: "Your account",
    answers: [
      {
        id: "accountant-clients",
        q: "I look after several businesses. Can I see them all at once?",
        a: ["Yes. Press All clients (or All businesses), under the business name, to see each business's next return and anything overdue on one screen. It only shows; nothing is changed there."],
        show: (f) => f.client_workspace,
      },
      {
        id: "support-access",
        q: "Can Kartaa's support team see my business?",
        a: ["Only if the owner gives access in Settings, Support access, and only the parts the owner chooses there, such as Customers or Sales invoices. Support can then only look, not change anything. Access ends by itself, and each time is in your audit log."],
      },
      {
        id: "data-location",
        q: "Where is my data kept?",
        a: ["In India."],
      },
      {
        id: "data-kept-how-long",
        q: "How long do you keep my data?",
        a: [
          "Your invoices, returns and other records stay for as long as your account is open.",
          "The files you upload, such as marketplace reports and purchase bills, are deleted two years after you upload them. That is after the annual GST return date for their year. What we read from them stays. Keep your own copy of every file you upload.",
          "We also keep a record of sign-ins and other security logs for one year, so a problem can be looked into later.",
        ],
      },
      {
        id: "close-business",
        q: "What happens when I close my business?",
        show: (f) => f.account_closure,
        a: [
          "The owner can close a business in Settings > Close this business, after downloading all its data.",
          "It turns read only at once and only the owner can still sign in to it, to download the data or undo the closing.",
          "After 30 days we erase everything: invoices, returns, products, customers, uploaded files and settings. It can't be brought back, so keep your download. GST law asks you to keep your records for 72 months.",
          "We email you when you close, 7 days before the erase and once it is done. Copies in our backups are deleted as those backups expire, within 35 days.",
        ],
      },
      {
        id: "files-after-annual-return",
        q: "When are my uploaded files deleted after the annual return?",
        show: (f) => f.annual_files,
        a: [
          "Once you record a year's annual return (GSTR-9) in Kartaa, as filed or as not required, the files uploaded in that year are deleted 30 days after the return's due date, or 30 days after you record it if that is later.",
          "Every owner gets an email when the date is set and again 7 days before. On the year's page you can choose Keep my files, and nothing is deleted until you allow it. If you reopen the annual return, nothing is deleted either.",
          "Only the uploaded files go. Your invoices, returns and the figures we read from the files stay. A year with no annual return recorded follows the two-year rule above. GST law asks you to keep your own records for 72 months, so download what you need first.",
        ],
      },
    ],
  },
];

/** The groups and answers to show with these switches; a group left with no answers is dropped. */
export function visibleGroups(features: Features, groups: HelpGroup[] = HELP_GROUPS): HelpGroup[] {
  return groups
    .map((g) => ({ ...g, answers: g.answers.filter((a) => !a.show || a.show(features)) }))
    .filter((g) => g.answers.length > 0);
}
