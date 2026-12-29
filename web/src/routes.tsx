import type { RouteObject } from "react-router-dom";

import { FEATURES } from "./features";
import { RequireAuth } from "./auth/AuthProvider";
import { PageTitle } from "./kit/PageTitle";
import { NotFound } from "./kit/NotFound";
import { BusinessesPage } from "./screens/businesses/BusinessesPage";
import { ClientsPage } from "./screens/clients/ClientsPage";
import { FilingHomePage } from "./screens/filing/FilingHomePage";
import { Portal3bGuidePage } from "./screens/filing/Portal3bGuidePage";
import { PortalGuidePage } from "./screens/filing/PortalGuidePage";
import { WorksheetPage } from "./screens/filing/WorksheetPage";
import { ReturnPage } from "./screens/filing/ReturnPage";
import { PurchasesPage } from "./screens/purchases/PurchasesPage";
import { ReviewPage } from "./screens/purchases/ReviewPage";
import { PurchaseInvoicePage } from "./screens/purchases/PurchaseInvoicePage";
import { SupplierNotesPage } from "./screens/purchases/SupplierNotesPage";
import { OwnAiReviewPage } from "./screens/ownai/OwnAiReviewPage";
import { AnnualReturnsPage } from "./screens/annual/AnnualReturnsPage";
import { AnnualYearPage } from "./screens/annual/AnnualYearPage";
import { Gstr2bPage } from "./screens/gstr2b/Gstr2bPage";
import { FilePeriodPage } from "./screens/periodfiles/FilePeriodPage";
import { PeriodFilesPage } from "./screens/periodfiles/PeriodFilesPage";
import { UploadsPage } from "./screens/uploads/UploadsPage";
import { UploadSectionPage } from "./screens/uploads/UploadSectionPage";
import { HeldRowsPage } from "./screens/uploads/HeldRowsPage";
import { CrosscheckPage } from "./screens/uploads/CrosscheckPage";
import { HelpPage } from "./screens/help/HelpPage";
import { NewSupportRequestPage, SupportRequestPage, SupportRequestsPage } from "./screens/help/SupportRequests";
import { LegalPage } from "./screens/legal/LegalPage";
import { HomePage } from "./screens/home/HomePage";
import { BusinessPage } from "./screens/onboarding/BusinessPage";
import { CustomerPage } from "./screens/customers/CustomerPage";
import { CustomersPage } from "./screens/customers/CustomersPage";
import { AcceptInvitePage } from "./screens/team/AcceptInvitePage";
import { TeamPage } from "./screens/team/TeamPage";
import { PlanPage } from "./screens/plan/PlanPage";
import { StockRedirect } from "./screens/stock/StockRedirect";
import { StockSettingPage } from "./screens/settings/StockSettingPage";
import { AdjustPage } from "./screens/invoices/AdjustPage";
import { DocumentPage } from "./screens/invoices/DocumentPage";
import { DocumentsPage } from "./screens/invoices/DocumentsPage";
import { DraftsPage } from "./screens/invoices/DraftsPage";
import { InvoicePage } from "./screens/invoices/InvoicePage";
import { CustomerOwedPage } from "./screens/payments/CustomerOwedPage";
import { PaymentSettingsPage } from "./screens/payments/PaymentSettingsPage";
import { ReceivablesPage } from "./screens/payments/ReceivablesPage";
import { ImportPage } from "./screens/products/ImportPage";
import { ProductPage } from "./screens/products/ProductPage";
import { ProductsPage } from "./screens/products/ProductsPage";
import { RootPage } from "./screens/root/RootPage";
import { ResetPage } from "./screens/reset/ResetPage";
import { SettingsPage, ToBusinessSetup } from "./screens/settings/SettingsPage";
import { AuditPage } from "./screens/settings/AuditPage";
import { DataPage } from "./screens/settings/DataPage";
import { ClosePage } from "./screens/settings/ClosePage";
import { DeleteLoginPage } from "./screens/settings/DeleteLoginPage";
import { NumberingPage } from "./screens/settings/NumberingPage";
import { SignaturePage } from "./screens/settings/SignaturePage";
import { LogoPage } from "./screens/settings/LogoPage";
import { InvoicingSettingPage } from "./screens/settings/InvoicingSettingPage";
import { RoundOffPage } from "./screens/settings/RoundOffPage";
import { RemindersPage } from "./screens/settings/RemindersPage";
import { TipsPage } from "./screens/settings/TipsPage";
import { SecurityPage } from "./screens/settings/SecurityPage";
import { MarketplacesPage } from "./screens/settings/MarketplacesPage";
import { SupportPage } from "./screens/settings/SupportPage";
import { SigninPage } from "./screens/signin/SigninPage";
import { SignupPage } from "./screens/signup/SignupPage";

// LLD-1 §11.2. Team and My account come in later S1 PRs.
export const routes: RouteObject[] = [
  { path: "/", element: <RootPage /> },
  { path: "/signup", element: <PageTitle title="Create your account"><SignupPage /></PageTitle> },
  { path: "/signin", element: <PageTitle title="Sign in"><SigninPage /></PageTitle> },
  { path: "/help", element: <PageTitle title="Help"><HelpPage /></PageTitle> }, // #615: open to anyone, signed in or not
  { path: "/privacy", element: <PageTitle title="Privacy policy"><LegalPage which="privacy" /></PageTitle> }, // #718: open to anyone
  { path: "/terms", element: <PageTitle title="Terms of use"><LegalPage which="terms" /></PageTitle> },
  { path: "/reset", element: <PageTitle title="Reset your password"><ResetPage /></PageTitle> },
  { path: "/onboarding/business", element: <PageTitle title="Set up your business"><RequireAuth><BusinessPage /></RequireAuth></PageTitle> },
  { path: "/businesses", element: <PageTitle title="Your businesses"><RequireAuth><BusinessesPage /></RequireAuth></PageTitle> },
  { path: "/clients", element: <PageTitle title="Clients"><RequireAuth><ClientsPage /></RequireAuth></PageTitle> }, // D-135, off until the switch is on
  { path: "/b/:businessId/help", element: <PageTitle title="Help"><RequireAuth><HelpPage /></RequireAuth></PageTitle> },
  // #812: support requests, raised and followed inside Kartaa
  { path: "/b/:businessId/help/requests", element: <PageTitle title="Your support requests"><RequireAuth><SupportRequestsPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/help/requests/new", element: <PageTitle title="Get help with a problem"><RequireAuth><NewSupportRequestPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/help/requests/:requestId", element: <PageTitle title="Support request"><RequireAuth><SupportRequestPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/home", element: <PageTitle title="Home"><RequireAuth><HomePage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/filing", element: <PageTitle title="Your GST filing"><RequireAuth><FilingHomePage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/annual-returns", element: <PageTitle title="Annual return (GSTR-9)"><RequireAuth><AnnualReturnsPage /></RequireAuth></PageTitle> }, // #706, off until the switch is on
  { path: "/b/:businessId/annual-returns/:fy", element: <PageTitle title="Annual return"><RequireAuth><AnnualYearPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/filing/:instanceId/worksheet", element: <PageTitle title="GSTR-3B worksheet"><RequireAuth><WorksheetPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/filing/:instanceId", element: <PageTitle title="Your return"><RequireAuth><ReturnPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/filing/:instanceId/portal-guide", element: <PageTitle title="Upload GSTR-1 on the GST portal"><RequireAuth><PortalGuidePage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/filing/:instanceId/portal-guide-3b", element: <PageTitle title="Enter GSTR-3B on the GST portal"><RequireAuth><Portal3bGuidePage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/uploads/crosscheck", element: <PageTitle title="Cross-check"><RequireAuth><CrosscheckPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/uploads/ai/:draftId", element: <PageTitle title="Check an invoice"><RequireAuth><OwnAiReviewPage /></RequireAuth></PageTitle> }, // #732, only reachable while the switch is on
  { path: "/b/:businessId/uploads/runs/:runId/held", element: <PageTitle title="Held rows"><RequireAuth><HeldRowsPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/uploads", element: <PageTitle title="Upload your reports"><RequireAuth><UploadsPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/uploads/amazon", element: <PageTitle title="Amazon files"><RequireAuth><UploadSectionPage section="amazon" /></RequireAuth></PageTitle> }, // #949
  { path: "/b/:businessId/uploads/flipkart", element: <PageTitle title="Flipkart files"><RequireAuth><UploadSectionPage section="flipkart" /></RequireAuth></PageTitle> }, // #949
  { path: "/b/:businessId/uploads/meesho", element: <PageTitle title="Meesho files"><RequireAuth><UploadSectionPage section="meesho" /></RequireAuth></PageTitle> }, // #949
  { path: "/b/:businessId/uploads/own-invoices", element: <PageTitle title="Your own invoices"><RequireAuth><UploadSectionPage section="own_invoices_excel" /></RequireAuth></PageTitle> }, // #949
  { path: "/b/:businessId/customers", element: <PageTitle title="Customers"><RequireAuth><CustomersPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/customers/new", element: <PageTitle title="New customer"><RequireAuth><CustomerPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/customers/:customerId", element: <PageTitle title="Customer"><RequireAuth><CustomerPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/products", element: <PageTitle title="Products"><RequireAuth><ProductsPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/products/import", element: <PageTitle title="Import products"><RequireAuth><ImportPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/products/new", element: <PageTitle title="New product"><RequireAuth><ProductPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/products/:productId", element: <PageTitle title="Product"><RequireAuth><ProductPage /></RequireAuth></PageTitle> },
  ...(FEATURES.invoicing
    ? [
        // #800: Stock is part of Products now; old links and bookmarks land there.
        { path: "/b/:businessId/stock", element: <StockRedirect /> },
        { path: "/b/:businessId/settings/plan", element: <PageTitle title="Invoicing plan"><RequireAuth><PlanPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/documents", element: <PageTitle title="Issued invoices"><RequireAuth><DocumentsPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/documents/:documentId", element: <PageTitle title="Invoice"><RequireAuth><DocumentPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/receivables", element: <PageTitle title="Money owed"><RequireAuth><ReceivablesPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/receivables/:customerId", element: <PageTitle title="Money owed"><RequireAuth><CustomerOwedPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/settings/payments", element: <PageTitle title="Payments"><RequireAuth><PaymentSettingsPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/documents/:documentId/adjust", element: <PageTitle title="Adjust invoice"><RequireAuth><AdjustPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/drafts", element: <PageTitle title="Draft invoices"><RequireAuth><DraftsPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/invoices/new", element: <PageTitle title="New invoice"><RequireAuth><InvoicePage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/invoices/:draftId", element: <PageTitle title="Invoice"><RequireAuth><InvoicePage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/purchases", element: <PageTitle title="Purchase invoices"><RequireAuth><PurchasesPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/gstr2b", element: <PageTitle title="Match with GSTR-2B"><RequireAuth><Gstr2bPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/file-period", element: <PageTitle title="File from your own invoices"><RequireAuth><FilePeriodPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/period-files", element: <PageTitle title="Monthly and quarterly files"><RequireAuth><PeriodFilesPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/purchase-notes", element: <PageTitle title="Supplier notes"><RequireAuth><SupplierNotesPage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/purchase-invoices/:reviewId", element: <PageTitle title="Purchase invoice"><RequireAuth><PurchaseInvoicePage /></RequireAuth></PageTitle> },
        { path: "/b/:businessId/purchases/:draftId", element: <PageTitle title="Check a purchase invoice"><RequireAuth><ReviewPage /></RequireAuth></PageTitle> },
      ]
    : []),
  { path: "/b/:businessId/settings", element: <PageTitle title="Business setup"><RequireAuth><SettingsPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/company", element: <RequireAuth><ToBusinessSetup part="company" /></RequireAuth> },
  { path: "/b/:businessId/onboarding/marketplaces", element: <PageTitle title="Marketplaces you sell on"><RequireAuth><MarketplacesPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/filing", element: <RequireAuth><ToBusinessSetup part="filing" /></RequireAuth> },
  { path: "/b/:businessId/settings/support", element: <PageTitle title="Support access"><RequireAuth><SupportPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/numbering", element: <PageTitle title="Invoice numbering"><RequireAuth><NumberingPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/signature", element: <PageTitle title="Invoice signature"><RequireAuth><SignaturePage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/logo", element: <PageTitle title="Invoice logo"><RequireAuth><LogoPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/stock", element: <PageTitle title="Stock"><RequireAuth><StockSettingPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/invoicing", element: <PageTitle title="Invoicing"><RequireAuth><InvoicingSettingPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/round-off", element: <PageTitle title="Round off"><RequireAuth><RoundOffPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/close", element: <PageTitle title="Close this business"><RequireAuth><ClosePage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/data", element: <PageTitle title="Your data"><RequireAuth><DataPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/audit", element: <PageTitle title="Audit log"><RequireAuth><AuditPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/team", element: <PageTitle title="Your team"><RequireAuth><TeamPage /></RequireAuth></PageTitle> },
  { path: "/invite/:token", element: <PageTitle title="Accept your invitation"><AcceptInvitePage /></PageTitle> },
  { path: "/b/:businessId/settings/tips", element: <PageTitle title="Tips and offers"><RequireAuth><TipsPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/reminders", element: <PageTitle title="Email reminders"><RequireAuth><RemindersPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/security", element: <PageTitle title="Two-step sign-in"><RequireAuth><SecurityPage /></RequireAuth></PageTitle> },
  { path: "/b/:businessId/settings/delete-login", element: <PageTitle title="Delete my login"><RequireAuth><DeleteLoginPage /></RequireAuth></PageTitle> },
  { path: "/account/security", element: <PageTitle title="Two-step sign-in"><RequireAuth><SecurityPage /></RequireAuth></PageTitle> },
  { path: "*", element: <PageTitle title="Page not found"><NotFound /></PageTitle> },
];
