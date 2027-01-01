/**
 * The text of the two public legal pages, /privacy and /terms (#718). Plain data, like helpContent.ts, so the pages,
 * their tests and a reviewer read the same words.
 *
 * OPERATOR holds the details Pankaj gave on 2026-12-14. He gave them as stand-ins for the invited test launch and
 * will give the final ones before the public launch (docs/OPEN_QUESTIONS.md, OQ-LEGAL-1). Change them here only.
 * The pages may say only what is switched on in production (docs/LEGAL_PAGES.md lists which sentence leans on
 * which switch).
 */
export const OPERATOR = {
  name: "3YP Labs",
  address: "A92, Park 5, 1st Floor, Signature Global Park 4&5, Sohna, Haryana 122103, India",
  grievanceOfficer: "Pankaj Kumar (Founder)",
  email: "support@kartaa.co.in",
  courts: "Sohna, Haryana",
  updated: "1 January 2027",
  // The same day, stored with each sign-up as the version accepted (#833). A new one is added to TERMS_VERSIONS in
  // app/src/app/modules/identity/service/consent.py in the same change.
  version: "2027-01-01",
} as const;

export type Block = string | { list: string[] } | { pairs: [string, string][] };
export type Section = { id: string; title: string; blocks: Block[] };
export type LegalDoc = { title: string; intro: Block[]; sections: Section[] };

const grievance = `Grievance Officer: ${OPERATOR.grievanceOfficer}, ${OPERATOR.email}. We acknowledge complaints within 48 hours and aim to resolve them within 30 days.`;

export const PRIVACY: LegalDoc = {
  title: "Privacy policy",
  intro: [],
  sections: [
    {
      id: "who",
      title: "1. Who we are",
      blocks: [
        `Kartaa ("Kartaa", "we", "us") is an online service at https://www.kartaa.co.in. It helps small businesses in India make GST invoices, and its software prepares GST return files for their own review. Kartaa is operated by ${OPERATOR.name}, ${OPERATOR.address}.`,
        "For the account data described below we decide why and how it is used (the Digital Personal Data Protection Act, 2023 calls this a Data Fiduciary). For the business records you create or upload about your own customers and suppliers, you decide why that data is processed, and we process it for you to provide the service.",
        `Contact for anything in this policy: ${OPERATOR.email}.`,
        grievance,
      ],
    },
    {
      id: "collect",
      title: "2. What data we collect",
      blocks: [
        "About you (account data):",
        {
          list: [
            "your name, email address and password (the password is stored only as a one-way hash);",
            "your two-step sign-in settings;",
            "your answers at sign-up, on Home and in Settings: that you accepted the Terms of use and this policy, which version and when, and whether you agreed to tips and offers by email, with the words you were shown and when;",
            "your role in each business and who invited you;",
            "a phone number, only if you ask us to call you when you close a business;",
            "the support requests you raise in Kartaa or by email: what you write to us and our replies;",
            "sign-in records and security logs: date and time, IP address, browser type and which pages or actions were requested. We use them for security and to stop misuse, and keep them for one year (section 7).",
            "how you opened Kartaa in each month: in a computer browser, a phone browser, the app installed from your browser, or the Android app, and the kind of device (Android, iPhone or iPad, Windows, Mac or other); and the days you opened it (the date only). Nothing more detailed: not the time, not how often in a day, and not your device model. We keep it for two years (section 7).",
            "where you came from when you signed up: the campaign tags of the link you followed (for example a newsletter or an advertisement), the name of the website that sent you (for example google.com, not the page you were on), and which \"Start with\" choice you picked.",
            "visits to our public pages (the front page, sign-in and sign-up) are counted without cookies and without recording who you are: only the date, the page, the name of the website that sent you and whether it was a phone or a computer.",
          ],
        },
        "About your business (business data):",
        {
          list: [
            "business name, GSTIN (which contains the PAN), addresses, state, filing frequency, and the logo, signature picture, UPI ID and bank account details (account name and number, IFSC, bank, branch and account type) if you add them to print on your invoices;",
            "invoices, credit and debit notes, customers, products, prices, HSN codes, stock, purchases, and payments you record as received;",
            "files you upload: marketplace reports (Amazon, Flipkart, Meesho), purchase bills and photos of bills, and GST portal files such as GSTR-2B;",
            "the returns and worksheets Kartaa prepares from that data (GSTR-1, GSTR-3B and the annual return worksheet).",
          ],
        },
        "About other people in your business records: the names, GSTINs, addresses, phone numbers and email addresses of your customers and suppliers that you enter or upload. You confirm you are allowed to share this data with us for preparing your invoices and returns.",
        "The bank account details you add are only printed on your invoices, so your buyers can pay you. We never use them to take or send money (Kartaa takes no payments today). We do not collect card details, bank passwords or PINs, Aadhaar numbers, or data from your device beyond what your browser sends.",
      ],
    },
    {
      id: "why",
      title: "3. Why we use it",
      blocks: [
        {
          pairs: [
            ["Create and secure your account, sign you in, send sign-in codes", "account data"],
            ["Make invoices, notes and PDFs; keep your product, customer and stock records", "business data"],
            ["Read uploaded reports and bills, and prepare GST return worksheets and files for your review", "business data and uploaded files"],
            ["Send you emails about your account: sign-in codes, invitations, due-date reminders (you can turn reminders off) and account closing", "your email address"],
            ["Email you GST tips, new features and offers from Kartaa, only if you agreed to them", "your email address and your choice"],
            ["Answer support requests you raise in Kartaa or by email, and see which problems come up most so we can fix them", "your requests and our replies, account data and, only with your permission, business data"],
            ["Security, stopping misuse, and keeping a record of changes to financial records", "account data, sign-in records"],
            ["Count how many people use Kartaa on computers, phones and installed apps, to decide which apps to build next", "how you opened Kartaa each month"],
            ["See, as counts, how people find Kartaa and how many keep using it, to improve Kartaa and decide where to tell people about it", "where you came from when you signed up, the days you opened Kartaa"],
            ["See which features are used and which businesses may need help (for example, set up but no invoice yet). Only our own staff see this, inside Kartaa's internal tools, with business names; staff who send service notices also see the account owner's email", "the days you opened Kartaa, the kinds of actions in your activity log (not what they contain), and how many invoices and return files you made (counts only)"],
          ],
        },
        "We do not sell your data or give it to advertisers. We do not use your business data to train AI models.",
        "Kartaa does not email or message your customers. When you send an invoice or a payment reminder, it goes from your own email or WhatsApp app.",
      ],
    },
    {
      id: "basis",
      title: "4. Legal basis and consent",
      blocks: [
        "We process account data and business data because you ask us to provide the service and you give consent when you sign up. You can withdraw consent at any time by closing your business or deleting your login (section 7). Withdrawing consent does not affect processing done before it, or records we must keep by law.",
        "Tips and offers are a separate choice. We email them only if you ticked the box at sign-up, said yes when Kartaa asked you on Home, or turned them on in Settings, and Kartaa works the same if you did not. You can stop them at any time in Settings, under Tips and offers.",
      ],
    },
    {
      id: "where",
      title: "5. Where your data is stored",
      blocks: [
        "Your GST and invoice data, uploaded files and account data are stored in India, on Amazon Web Services (AWS) in Mumbai. Scans and photos of invoices and bills that you upload, on their own or in a zip, are read by the AI bill reader inside AWS in India (Mumbai or Hyderabad). The static files of our website (pages, images and scripts, with no personal data) are delivered through AWS CloudFront's worldwide network.",
      ],
    },
    {
      id: "share",
      title: "6. Who we share it with",
      blocks: [
        "Only these service providers, which may use the data solely to run Kartaa:",
        {
          list: [
            "Amazon Web Services: hosting, database, file storage, sign-in and email sending, in Mumbai.",
            "AI bill reader: a scan or photo of an invoice or bill that you upload, on its own or in a zip, is read by Anthropic's Claude model running inside Amazon Bedrock in India, because Kartaa can't read it any other way. Only that file is read. It stays within AWS in India and is not used to train the model.",
            "Zoho Mail (Zoho Corporation): our own mailboxes, such as support@kartaa.co.in, in its India data centre. Emails you send us, and copies of support requests you raise in Kartaa, are kept there.",
          ],
        },
        "We share data with government or law enforcement only when Indian law requires it. We never file returns or send data to the GST portal on your behalf. You download the files and upload them yourself.",
      ],
    },
    {
      id: "keep",
      title: "7. How long we keep it",
      blocks: [
        {
          list: [
            "While your business is open in Kartaa, we keep its records so you can use them. Invoices, credit and debit notes, returns and other business records are not deleted on a timer.",
            "Files you upload (marketplace reports, bills) are deleted automatically two years after you upload them. What Kartaa read from them stays. Once you record a year's annual GST return (GSTR-9) in Kartaa, as filed or as not required, the files uploaded in that year are deleted earlier: 30 days after that return's due date, or 30 days after you record it if that is later. We email every owner when the date is set and again 7 days before, and you can ask us to keep the files from that year's page. Keep your own copy of every file you upload.",
            "Sign-in records and security logs are kept for one year and then deleted. Indian cyber-security and data-protection rules ask us to keep them.",
            "The record of your acceptance of the terms and of your tips and offers choices is kept while you have a login, and after you delete it without your name and email, as proof of what was agreed.",
            "The monthly record of how you opened Kartaa and the record of the days you opened it are kept for two years and then deleted. Where you came from when you signed up is kept while you have a login. All of these are deleted when you delete your login.",
            "The record of changes to invoices and returns is kept for as long as the records it describes.",
            "Support requests you raise in Kartaa, with our replies, stay with the business while it is open, so everyone who can see them can follow them. They are erased with the business when it is closed. If you delete your login, the requests you raised stay with the business without your name and email.",
            "Closing a business. The owner can close a business from Settings. You first download all its data. For 30 days after closing, the business is read-only: the owner can still sign in, download and undo the closing, and other team members and share links stop working. We email the owner at closing, 7 days before the end and when the erasing is done. We may email or call you in those 30 days to ask whether you really want to leave.",
            "What is erased. On day 30 we erase everything the business holds in Kartaa: invoices, credit and debit notes, customers, products, purchase bills, uploaded files, prepared and filed returns, logos and signature pictures. Invoices and returns are not kept after that, and we cannot bring them back. Your download is your only copy.",
            "What stays after erasing. A record that the business was closed and when (without its name), the reasons ticked in the exit survey, the record of the closing itself, and the one-year sign-in records and security logs. None of these holds your invoices, customers or returns.",
            "Backups. Erased data can remain in our encrypted backups until they expire by themselves: database backups for up to 35 days after erasing, and earlier versions of stored files for up to 30 days. We do not use backups to bring an erased business back. If we ever restore the database from a backup, we erase closed businesses again.",
            "Team members. If you are a team member and not an owner, you can delete your own login from Settings. Your name and email are removed, you are signed out everywhere and you lose access to every business. The invoices and other records you made stay with the business. An owner must close the business first.",
            "Kartaa is a tool, not your record keeper. GST law asks you to keep your accounts and records for 72 months from the due date of the annual return for the year they relate to, and longer if an appeal, revision or investigation is pending (CGST Act, section 36). Download your data before closing a business and keep that download safe: after day 30 we no longer have your records.",
          ],
        },
      ],
    },
    {
      id: "rights",
      title: "8. Your rights",
      blocks: [
        "You can:",
        {
          list: [
            "ask what personal data we hold about you and how we use it;",
            "correct or update it (most of it you can edit yourself in Settings);",
            "have it erased: an owner by closing the business in Settings, a team member by deleting their login in Settings (section 7);",
            "nominate someone to use these rights if you die or cannot act;",
            "complain to our Grievance Officer, and then to the Data Protection Board of India.",
          ],
        },
        `Write to ${OPERATOR.email} from your registered email address. We may ask you to confirm who you are.`,
        "Issued invoices and returns you have marked as filed cannot be silently changed or deleted while the business is open, because tax records must stay auditable. You adjust them with credit notes, debit notes or cancellation.",
      ],
    },
    {
      id: "security",
      title: "9. Security",
      blocks: [
        "We follow reasonable security practices under the Information Technology Act, 2000 and its rules. These include encryption in transit (HTTPS) and at rest, separate data for each business, two-step sign-in, short sign-in sessions, access only for invited people, and a record of every change to financial records. If a personal data breach happens, we will tell the affected users and the authorities as the law requires.",
      ],
    },
    {
      id: "cookies",
      title: "10. Cookies",
      blocks: [
        "We use only essential cookies: one keeps you signed in, and one remembers that you have signed in on this device so the address www.kartaa.co.in opens the app. We show no advertisements and load no advertising or tracking scripts or cookies.",
      ],
    },
    { id: "children", title: "11. Children", blocks: ["Kartaa is for businesses. You must be 18 or older to use it."] },
    {
      id: "changes",
      title: "12. Changes",
      blocks: ['We will post changes here and change the "Last updated" date. For important changes we will also email business owners before they take effect.'],
    },
  ],
};

export const TERMS: LegalDoc = {
  title: "Terms of use",
  intro: [
    `These terms are an agreement between you and ${OPERATOR.name}, ${OPERATOR.address} ("Kartaa", "we", "us"), which runs the Kartaa service at https://www.kartaa.co.in. By creating an account or using Kartaa, you agree to these terms and to our Privacy policy. If you use Kartaa for a business, you confirm you are allowed to accept these terms for it.`,
  ],
  sections: [
    {
      id: "what",
      title: "1. What Kartaa does, and what it does not",
      blocks: [
        "Kartaa helps you make GST invoices, keep product, customer, purchase and stock records, and its software prepares GST return worksheets and files (such as GSTR-1 and GSTR-3B) from your own invoices and uploaded marketplace reports.",
        {
          list: [
            "The Kartaa software prepares return files for you to review. Kartaa does not file returns on your behalf and does not act as your GST Practitioner. You check the figures, then upload or enter them on the GST portal yourself.",
            'Kartaa is not tax, legal or accounting advice. Rules, rates and portal steps shown in the app are general information, and some are marked "Needs a CA check" or "Not checked". Ask a qualified Chartered Accountant or tax professional for decisions about your business.',
            "You are responsible for your tax filings, including what you file, deadlines, and payment of tax, interest, late fees and penalties.",
            "Marketplace reports, orders, settlements and invoices are different records. Kartaa shows what it read and holds rows it could not place. You decide how they are treated.",
            "Kartaa does not create e-invoices (invoices that need an invoice reference number from the government's e-invoice system). If e-invoicing applies to your business, Kartaa will not issue invoices to your GST-registered buyers.",
            "A signature you add to your invoices in Kartaa is a picture of your signature. It is not a digital signature.",
            "What the AI bill reader fills in from a photo or scan is a suggestion. Check it before you save it.",
            "Kartaa is not affiliated with Amazon, Flipkart or Meesho. Their names belong to their owners.",
          ],
        },
      ],
    },
    {
      id: "account",
      title: "2. Your account",
      blocks: [
        {
          list: [
            "You must be 18 or older and give true details.",
            "Keep your password and two-step sign-in codes secret. You are responsible for what happens under your account, and for the people you invite and the roles you give them.",
            `Tell us at ${OPERATOR.email} straight away if you think someone else has used your account.`,
          ],
        },
      ],
    },
    {
      id: "data",
      title: "3. Your data",
      blocks: [
        {
          list: [
            "You own your business data. You give us permission to store and process it only to provide Kartaa to you, as described in the Privacy policy.",
            "You confirm you may share the personal data of your customers, suppliers and staff that you enter or upload.",
            "Your GST and invoice data is stored in India, on Amazon Web Services.",
            "Kartaa is a tool, not your record keeper. GST law requires you to keep your own accounts and records (CGST Act, sections 35 and 36). Keep your own copy of every file you upload and every return file you download.",
            "While a business is open you can download its invoices as PDF, its registers as Excel and its GST return files. The owner can also download everything the business holds as one file from Settings.",
            "Your invoices, returns and other records stay in Kartaa for as long as the business is open. Files you upload are deleted as the Privacy policy describes. We keep sign-in records and security logs for one year.",
            "Issued invoices and notes cannot be edited or deleted. You change them with credit notes, debit notes or cancellation, so your records stay auditable.",
          ],
        },
      ],
    },
    {
      id: "use",
      title: "4. Acceptable use",
      blocks: [
        "You must not: use Kartaa for fake or fraudulent invoices, or to evade tax; upload malware or files you have no right to; try to reach another business's data; probe, overload or reverse-engineer the service; or resell it without our written permission. We may suspend accounts that break these rules, and report illegal activity where the law requires.",
      ],
    },
    {
      id: "price",
      title: "5. Price and payment",
      blocks: [
        {
          list: [
            "Kartaa is free for now, for invited users. Nothing is charged and we do not ask for payment details.",
            "Paid plans will start later. We will email you the prices and the payment and refund terms at least 30 days before paid plans start, and at least 30 days before any later price change. Nothing is charged until you choose a plan. You can close your business before then and pay nothing.",
          ],
        },
      ],
    },
    {
      id: "availability",
      title: "6. Availability and changes",
      blocks: [
        "We work to keep Kartaa available and accurate, but we do not promise it will be uninterrupted or free of errors. We may change or stop features. GST law and the GST portal change often; we update Kartaa when we can, but it may lag behind a change.",
      ],
    },
    {
      id: "liability",
      title: "7. Limitation of liability",
      blocks: [
        "To the extent Indian law allows:",
        {
          list: [
            'Kartaa is provided "as is". You must check every figure before you file or send it.',
            "We are not liable for tax, interest, late fees, penalties, lost profits or indirect losses arising from your use of Kartaa, a return you filed, or a delay or outage.",
            "Our total liability for any claim is limited to the fees you paid us in the 3 months before the claim, or Rs 1,000 if you paid nothing.",
          ],
        },
        "Nothing here limits liability that cannot be limited under Indian law, such as for fraud.",
      ],
    },
    {
      id: "ending",
      title: "8. Ending the agreement",
      blocks: [
        "The owner can close a business at any time from Settings. Closing asks you to download all its data first. For 30 days after closing the business is read-only and the owner can undo the closing. On day 30 we erase everything the business holds, including invoices and filed returns, and we cannot bring it back. Copies in our backups expire by themselves up to 35 days later. You remain responsible for keeping your own GST records for the period the law requires. A team member who is not an owner can delete their own login from Settings. The Privacy policy, section 7, has the details.",
        "We may suspend or close an account that breaks these terms. If we stop the service, we will give you at least 30 days' notice by email. If we close a business, you get the same 30 days to download its data before it is erased.",
      ],
    },
    {
      id: "ip",
      title: "9. Intellectual property",
      blocks: ["The Kartaa software, name, logo and content belong to us. You get a personal, non-transferable right to use Kartaa while your account is open. Your data stays yours."],
    },
    {
      id: "law",
      title: "10. Governing law and disputes",
      blocks: [`These terms are governed by the laws of India. Courts at ${OPERATOR.courts} have exclusive jurisdiction. Please write to ${OPERATOR.email} first. Most problems can be sorted out quickly.`],
    },
    { id: "grievance", title: "11. Grievances and contact", blocks: [grievance] },
    {
      id: "changes",
      title: "12. Changes to these terms",
      blocks: ['We will post changes here and change the "Last updated" date. For important changes, we will email business owners at least 15 days before they take effect. If you keep using Kartaa after that, you accept the new terms.'],
    },
  ],
};
