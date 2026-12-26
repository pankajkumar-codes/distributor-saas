// The words people agree to (#833). The server stores them with each answer, so they are kept equal to
// app/src/app/modules/identity/service/consent.py: tests/tools/test_consent_wording.py fails when they differ.
export const TIPS_SIGNUP = "Email me GST tips, new features and offers. Optional, and you can stop them any time in Settings.";
export const TIPS_ASK = "Want GST tips, new features and offers by email?";
export const TIPS_ASK_NOTE = "You can stop them any time in Settings.";
export const TIPS_SETTINGS = "GST tips, new features and offers from Kartaa, by email.";

/** The two boxes on the sign-up page: the version of the terms accepted ("" while not), and tips and offers. */
export type SignupChoices = { terms: string; tips: boolean };
export const NO_CHOICES: SignupChoices = { terms: "", tips: false };
