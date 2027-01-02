import type { ChangeText } from "../../kit/ConfirmChange";
import { PLATFORM_OPTIONS, type Channels } from "../onboarding/BusinessPage";

/*
 * What each on/off setting's pop-up says (#811, D-185). Every sentence states what the code does today: change it in
 * the same change as the behaviour. docs/SETTINGS_CONFIRMATIONS.md lists the settings and where each one is checked.
 */
const CHANGES = "What changes";
const GET = "What you get";
const LOSE = "What stops";
const STAYS = "What stays the same";

const ROUND_STAYS = [
  "Invoices already issued don't change, and a credit or debit note follows its invoice.",
  "The taxable value and GST always stay exact.",
];
export const roundOffText = (on: boolean): ChangeText =>
  on
    ? {
        title: "Round invoice totals to the nearest rupee?",
        parts: [
          {
            heading: CHANGES,
            points: [
              "Invoices you issue from now on will be rounded: ₹100.49 becomes ₹100 and ₹100.50 becomes ₹101. This includes drafts you haven't issued yet.",
              "The difference prints on its own Round off line.",
            ],
          },
          { heading: STAYS, points: ROUND_STAYS },
        ],
        confirm: "Yes, round totals",
      }
    : {
        title: "Stop rounding invoice totals?",
        parts: [
          {
            heading: CHANGES,
            points: [
              "Invoices you issue from now on won't be rounded. They show exact paise, with no Round off line. This includes drafts you haven't issued yet.",
            ],
          },
          { heading: STAYS, points: ROUND_STAYS },
        ],
        confirm: "Yes, stop rounding",
      };

/** `drafts` says how many are unfinished, such as "3" or "more than 100"; empty when there are none or it isn't known. */
export const invoicingText = (on: boolean, drafts = ""): ChangeText =>
  on
    ? {
        title: "Turn on invoicing?",
        parts: [
          {
            heading: GET,
            points: [
              "You can create invoices, credit notes and debit notes, and adjust or cancel invoices.",
              "Invoices with live numbers go into your GST returns. Practice invoices don't.",
            ],
          },
          {
            heading: STAYS,
            points: ["Your invoice settings are as you left them, and your invoice numbers carry on from where they stopped."],
          },
        ],
        confirm: "Yes, turn on invoicing",
      }
    : {
        title: "Turn off invoicing?",
        parts: [
          {
            heading: LOSE,
            points: [
              "You can no longer create invoices, credit notes or debit notes, or adjust or cancel an invoice.",
              drafts ? `Drafts are kept, but you can't finish them. You have ${drafts} unfinished now.` : "Drafts are kept, but you can't finish them.",
            ],
          },
          {
            heading: STAYS,
            points: [
              "Invoices already issued stay. You can open and download them, and record payments.",
              "They still count in this month's GST and in your other returns.",
            ],
          },
        ],
        warning: "If an issued invoice needs correcting, do that before you turn invoicing off.",
        confirm: "Yes, turn off invoicing",
      };

export const stockText = (on: boolean): ChangeText =>
  on
    ? {
        title: "Turn on stock?",
        parts: [
          {
            heading: GET,
            points: [
              "Each product shows how many you have in stock.",
              "Sales take stock out, and purchase bills for goods you sell add it.",
            ],
          },
          {
            heading: "What you need to do",
            points: [
              "Enter each product's opening stock, the quantity you hold today. Counting starts from the moment you turn this on.",
              "If stock was on before, the count starts afresh. Earlier entries are kept but no longer count or show.",
            ],
          },
        ],
        confirm: "Yes, turn on stock",
      }
    : {
        title: "Turn off stock?",
        parts: [
          {
            heading: LOSE,
            points: [
              "Stock counts, Add stock and stock history no longer show.",
              "Invoices, credit and debit notes and purchase bills no longer change stock.",
            ],
          },
          { heading: STAYS, points: ["Your products, prices, invoices and purchase bills don't change."] },
        ],
        warning: "If you turn it on again later, the count starts afresh and you enter opening stock again for each product.",
        confirm: "Yes, turn off stock",
      };

export const remindersText = (on: boolean): ChangeText =>
  on
    ? {
        title: "Turn on reminder emails?",
        parts: [
          {
            heading: GET,
            points: [
              "An email 3 days before a GST return is due, and once more within 7 days after the due date if it is overdue, unless you have marked it filed.",
              "This is for every business you own.",
            ],
          },
          { heading: STAYS, points: ["Other owners keep their own setting."] },
        ],
        confirm: "Yes, turn on reminders",
      }
    : {
        title: "Turn off reminder emails?",
        parts: [
          {
            heading: LOSE,
            points: ["We won't email you before a GST return is due, or when one is overdue, for any business you own."],
          },
          { heading: STAYS, points: ["Other owners keep their own setting."] },
        ],
        warning: "Check your due dates on Home, so that you don't miss one.",
        confirm: "Yes, turn off reminders",
      };

const TIPS_STAY = ["Sign-in codes, GST due-date reminders and other emails about your account don't depend on this."];
export const tipsText = (on: boolean): ChangeText =>
  on
    ? {
        title: "Turn on tips and offers?",
        parts: [
          { heading: GET, points: ["Emails with GST tips, new features and offers from Kartaa.", "You can stop them here at any time."] },
          { heading: STAYS, points: TIPS_STAY },
        ],
        confirm: "Yes, email me",
      }
    : {
        title: "Turn off tips and offers?",
        parts: [
          { heading: LOSE, points: ["We won't email you GST tips, news of new features or offers."] },
          { heading: STAYS, points: TIPS_STAY },
        ],
        confirm: "Yes, turn off",
      };

export const twoStepText = (on: boolean, supportStaff: boolean): ChangeText =>
  on
    ? {
        title: "Turn on two-step sign-in?",
        parts: [
          {
            heading: CHANGES,
            points: [
              "Signing in will ask for your password and a 6-digit code from an authenticator app, so a stolen password alone can't open your account.",
              "You'll need the phone with that app each time you sign in.",
            ],
          },
          { heading: "Next step", points: ["We show a code to scan with the app. It turns on only after you enter the 6 digits."] },
        ],
        confirm: "Yes, set it up",
      }
    : {
        title: "Turn off two-step sign-in?",
        parts: [
          {
            heading: LOSE,
            points: [
              "Signing in will ask only for your password.",
              ...(supportStaff ? ["You can't view any business until you turn it on again."] : []),
            ],
          },
        ],
        warning: "Turning it off makes your account easier to break into.",
        confirm: "Yes, turn it off",
        back: "Keep it on",
      };

export const liveNumberingText = (firstNumber: string): ChangeText => ({
  title: "Turn on live numbering?",
  parts: [
    {
      heading: CHANGES,
      points: [
        `From now on your invoices, credit notes and debit notes get real numbers (${firstNumber} and on).`,
        "They are legal documents for your customers and go into your GST returns.",
      ],
    },
  ],
  warning: "This can't be turned off again.",
  confirm: "Yes, turn on live numbering",
});

/** `sections` names what the owner ticked, as in "Customers and Sales invoices" (D-195). */
export const supportAccessText = (on: boolean, sections = ""): ChangeText =>
  on
    ? {
        title: "Let our support team view your business?",
        parts: [
          {
            heading: CHANGES,
            points: [
              `Our support team can see only this: ${sections}.`,
              "Everything else in your business stays closed to them.",
              "Every page they open goes into your audit log.",
            ],
          },
          {
            heading: "Limits",
            points: [
              "They can't change anything or file returns, and they never see your password.",
              "Access ends on its own. You can end it sooner, or change what they can see.",
            ],
          },
        ],
        confirm: "Yes, give access",
      }
    : {
        title: "End support access now?",
        parts: [
          {
            heading: LOSE,
            points: ["Our support team can't open your business from their next request. If they are helping you now, they stop."],
          },
          { heading: STAYS, points: ["Every page support opened stays in your audit log.", "You can give access again at any time."] },
        ],
        confirm: "Yes, end access",
      };

/** The owner changes what an access already given shows. */
export const supportSectionsText = (sections: string): ChangeText => ({
  title: "Change what our support team can see?",
  parts: [
    { heading: CHANGES, points: [`From their next request, our support team can see only this: ${sections}.`, "This change goes into your audit log."] },
    { heading: STAYS, points: ["Access still ends at the same time.", "They still can't change anything or file returns."] },
  ],
  confirm: "Yes, change it",
});

/** The payment QR code is on while a UPI ID is saved. */
export const upiQrText = (on: boolean, upiId: string, upiName: string): ChangeText =>
  on
    ? {
        title: "Print a payment QR code on your invoices?",
        parts: [
          {
            heading: GET,
            points: [
              "Invoices you issue from now on print a UPI QR code for their total.",
              `Buyers who scan it pay ${upiId}${upiName ? ` (${upiName})` : ""}. Check that it is right.`,
            ],
          },
          { heading: STAYS, points: ["Invoices already issued don't change.", "You still record each payment yourself."] },
        ],
        confirm: "Yes, print the QR code",
      }
    : {
        title: "Stop printing the payment QR code?",
        parts: [
          { heading: LOSE, points: ["Invoices you issue from now on have no UPI QR code.", "Your saved UPI ID is removed from this page."] },
          { heading: STAYS, points: ["Invoices already issued keep their QR code."] },
        ],
        confirm: "Yes, stop printing it",
      };

/** The bank details are asked about on every save, not only on and off: one wrong digit sends a buyer's money elsewhere. */
export const bankText = (d: { account_name: string; account_number: string; ifsc: string; bank_name: string; branch: string }): ChangeText => ({
  title: "Print these bank details on your invoices?",
  parts: [
    {
      heading: "Check each one",
      points: [`Account name: ${d.account_name}`, `Account number: ${d.account_number}`, `IFSC: ${d.ifsc}`, `Bank: ${d.bank_name}${d.branch ? `, ${d.branch}` : ""}`],
    },
    {
      heading: STAYS,
      points: ["Invoices already issued don't change.", "You still record each payment yourself."],
    },
  ],
  warning: "Buyers will send money to this account. Kartaa can't check that it is yours.",
  confirm: "Yes, print them",
});

export const removeBankText: ChangeText = {
  title: "Remove your bank details?",
  parts: [
    { heading: LOSE, points: ["Invoices you issue from now on have no bank details.", "They are deleted from this page."] },
    { heading: STAYS, points: ["Invoices already issued keep their bank details."] },
  ],
  confirm: "Yes, remove them",
};

export const removePictureText = (what: "logo" | "signature"): ChangeText => ({
  title: `Remove your ${what}?`,
  parts: [
    {
      heading: LOSE,
      points: [
        what === "logo"
          ? "Invoices, credit notes and debit notes you issue from now on print without your logo."
          : "Invoices, credit notes and debit notes you issue from now on leave the space blank for a hand signature.",
      ],
    },
    { heading: STAYS, points: [`Documents already issued keep the ${what} they had.`, "You can add one again at any time."] },
  ],
  confirm: `Yes, remove the ${what}`,
});

const listed = (names: string[]) => (names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);

/** Where the business sells: one pop-up for every tick added or removed in one save. */
export function placesText(before: Channels, after: Channels): ChangeText {
  const label = (o: (typeof PLATFORM_OPTIONS)[number]) => o.label;
  const added = PLATFORM_OPTIONS.filter((o) => after[o.value] && !before[o.value]);
  const removed = PLATFORM_OPTIONS.filter((o) => before[o.value] && !after[o.value]);
  const isMarket = (o: (typeof PLATFORM_OPTIONS)[number]) => o.value !== "own_invoices";
  const parts: ChangeText["parts"] = [];
  if (added.length) {
    const points = [`Upload your reports gets a place for ${listed(added.map(label))}.`];
    const markets = added.filter(isMarket).map(label);
    if (markets.length) {
      points.push(`If you also make invoices in Kartaa, we ask for the ${listed(markets)} files, or a note that you had no sales there, before you make a return file.`);
    }
    parts.push({ heading: GET, points });
  }
  if (removed.length) {
    const points = [`Upload your reports no longer has a place for ${listed(removed.map(label))}.`];
    const markets = removed.filter(isMarket).map(label);
    if (markets.length) points.push(`We no longer ask for the ${listed(markets)} files before you make a return file.`);
    parts.push({ heading: LOSE, points });
  }
  parts.push({ heading: STAYS, points: ["Reports you have uploaded and sales already added to your returns stay, and still count."] });
  const gone = removed.filter(isMarket).map(label);
  return {
    title: !removed.length ? `Turn on ${listed(added.map(label))}?` : !added.length ? `Turn off ${listed(removed.map(label))}?` : "Change where you sell?",
    parts,
    warning: gone.length ? `If you sold on ${listed(gone)} in a month whose return isn't finished, upload that report first.` : undefined,
    confirm: "Yes, save this",
  };
}
