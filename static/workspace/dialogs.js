import {
  S,
  $,
  ic,
  esc,
  money,
  compact,
  iso,
  fmtDate,
  owner,
  byId,
  badge,
  pillIcon,
  navBtn,
  actBtn,
  table,
  person,
  cell,
  empty,
  field,
  inp,
  select,
  textarea,
  check,
  note,
  facts,
  options,
  emi,
  modal,
  closeModal,
  toast,
  form,
  api,
  download,
  reportUrl,
  navigate,
  icons,
  setData,
  reload,
  initials,
} from "./core.js";
import { groups, mapPage, allowed, policyBody } from "./pages.js";
const ROLES = [
  "Customer",
  "Loan Officer",
  "Credit Manager",
  "Administrator",
  "Finance Manager",
  "Sales Officer",
  "Collection Manager",
];
const STAGES = [
  "Submitted",
  "Document verification",
  "KYC verification",
  "Credit assessment",
  "Eligibility assessment",
  "Awaiting decision",
  "Approved",
  "Sanctioned",
  "Accepted",
  "Disbursed",
];
const DOCS = [
  "PAN",
  "Identity proof",
  "Address proof",
  "Salary slip",
  "Bank statement",
  "Income tax return",
  "Business proof",
  "Vehicle quotation",
  "Proforma invoice",
  "RC",
  "Insurance",
  "Used vehicle valuation",
  "Dealer documents",
  "Co-applicant documents",
];
const num = (name, val, min, max, step = 1) =>
  inp(name, val, "number", `required min="${min}" max="${max}" step="${step}"`);
const attr = (id) => `data-id="${esc(id)}"`;
const history = (xs) =>
  `<div class="case-history">${[...xs]
    .reverse()
    .map(
      (h) =>
        `<div><span>${ic("check", 10)}</span><section><strong>${esc(h.action)}${h.internal ? " <small>Internal</small>" : ""}</strong><p>${esc(h.note)}</p><small>${esc(h.actor)} · ${fmtDate(h.date)}</small></section></div>`,
    )
    .join("")}</div>`;
const chip = (a) =>
  `<div class="loan-chip">${pillIcon("car-front", "lavender", 21)}<div><small>${esc(a.id)}</small><strong>${esc(a.product)}</strong><span>${esc(owner(a.owner))}</span></div>${badge(a.stage)}</div>`;
const heading = (text, sub = "") =>
  `<h3 class="form-section-title">${esc(text)}</h3>${sub ? `<p class="form-help">${esc(sub)}</p>` : ""}`;
const passwordField = (label, name, autocomplete = "current-password") =>
  `<label class="form-field"><span>${esc(label)}</span><span class="password-shell"><input class="form-control" name="${esc(name)}" type="password" required minlength="10" autocomplete="${esc(autocomplete)}"><button type="button" class="password-toggle" data-password-toggle="${esc(name)}" aria-label="Show password">${ic("eye", 16)}</button></span></label>`;
let draft = {},
  step = 0,
  caseTab = "Overview",
  applicationOtpTimer = null,
  applicationContactTimer = null,
  applicationContactStatus = { sms: null, email: null },
  authMode = "login",
  authChallenge = "",
  panChallenge = "",
  pendingRegistration = null,
  panDuplicateCustomerId = "",
  authEmail = "",
  recovery = "",
  recoveryLogin = false,
  authRole = "customer",
  importRows = [];
const PORTAL_ROLE_MAP = {
  "/customer": "customer",
  "/loan-officer": "loan_officer",
  "/credit-manager": "credit_manager",
  "/finance-manager": "finance_manager",
  "/finance-audit": "finance_audit",
  "/administrator": "administrator",
  "/branch-manager": "branch_manager",
  "/customer-support": "customer_support_executive",
  "/sales-officer": "sales_officer",
  "/collection-manager": "collection_manager",
};
const ROLE_OPTIONS = [
  ["customer", "Customer Portal"],
  ["loan_officer", "Loan Officer Portal"],
  ["credit_manager", "Credit Manager Portal"],
  ["finance_manager", "Finance Manager Portal"],
  ["administrator", "Administrator Portal"],
  ["branch_manager", "Branch Manager Portal"],
  ["customer_support_executive", "Customer Support Executive Portal"],
  ["sales_officer", "Sales Officer Portal"],
  ["collection_manager", "Collection Manager Portal"],
  ["finance_audit", "Finance & Audit Portal"],
];
export function showAuth(mode = "login", role = "") {
  authMode = mode;
  if (!role && Object.keys(PORTAL_ROLE_MAP).some((prefix) => location.pathname.startsWith(prefix)))
    authRole = PORTAL_ROLE_MAP[Object.keys(PORTAL_ROLE_MAP).find((prefix) => location.pathname.startsWith(prefix))];
  if (role) authRole = role;
  if (authRole === "finance_audit") {
    S.portalContext = "finance_audit";
    if (!location.pathname.startsWith("/finance-audit/")) {
      const portalPage = mode === "register" ? "register" : "login";
      history.replaceState(null, "", `/finance-audit/${portalPage}/`);
    }
  }
  if (
    authRole !== "finance_audit" &&
    !ROLE_OPTIONS.some(([code]) => code === authRole)
  )
    authRole = "customer";
  const panVerify = mode === "pan-verify",
    otp = mode === "verify" || panVerify,
    reg = mode === "register",
    inviteAccept = mode === "invite-accept",
    reset = mode === "reset",
    request = mode === "otp",
    financeAudit = authRole === "finance_audit";
  const inviteToken = inviteAccept
    ? new URLSearchParams(location.hash.slice(1)).get("invite") || ""
    : "";
  const roleName =
    ROLE_OPTIONS.find(([code]) => code === authRole)?.[1] ||
    (authRole === "finance_audit" ? "Finance & Audit Portal" : "Customer Portal");
  const customer = authRole === "customer";
  const roleField = financeAudit
    ? `<input type="hidden" name="role" value="finance_audit"><div class="info-note">${ic("landmark", 16)}<span>Finance &amp; Audit Portal</span></div>`
    : field(
        "Portal role",
        select("role", ROLE_OPTIONS, authRole, 'id="auth-role" required'),
      );
  const employeeField = customer
    ? ""
    : field(
        "Employee ID",
        inp(
          "employee_id",
          "",
          "text",
          financeAudit
            ? 'autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="Assigned employee ID"'
            : 'autocomplete="username"',
        ),
        financeAudit ? "Enter your assigned employee ID, not your email address." : "",
      );
  const loginFields = otp
    ? field("Six-digit code", inp("code", "", "text", 'required maxlength="6" pattern="[0-9]{6}" inputmode="numeric" autocomplete="one-time-code"'))
    : customer
      ? field("Email address or mobile", inp("email", authEmail, "text", 'required autocomplete="username"'))
      : `${employeeField}${field("Official email", inp("email", authEmail, "email", `required autocomplete="${financeAudit ? "email" : "username"}"`))}`;
  const registrationFields = financeAudit
    ? inviteAccept
      ? `<input type="hidden" name="invitation_token" value="${esc(inviteToken)}"><div class="info-note">${ic("shield-check", 16)}<span>This administrator-issued link activates the registered employee account once.</span></div>`
      : `${field("Employee full name", inp("full_name", "", "text", 'required minlength="2" maxlength="120" autocomplete="name"'))}${field("Employee ID", inp("employee_id", "", "text", 'required maxlength="80" autocomplete="off"'))}${field("Official email address", inp("email", authEmail, "email", 'required autocomplete="email"'))}${field("Mobile number", inp("mobile", "", "tel", 'required pattern="[6-9][0-9]{9}" maxlength="10" autocomplete="tel"'))}${field("Department", select("department", ["Finance Department", "Accounts Department", "Treasury Department", "Internal Audit Department", "Compliance Department"], "", "required"))}${field("Designation", select("designation", ["CFO", "Finance Manager", "Accounts Manager", "Accounts Executive", "Accounts Payable Executive", "Accounts Receivable Executive", "Treasury Manager", "Budget Manager", "Internal Auditor", "Audit Manager", "Compliance Officer"], "", "required"))}${field("Branch", inp("branch", "", "text", 'required maxlength="200" autocomplete="organization"'))}${field("Reporting manager", inp("reporting_manager", "", "text", 'required minlength="2" maxlength="120"'))}${passwordField("Password", "password", "new-password")}${passwordField("Confirm password", "confirm_password", "new-password")}${check("terms_accepted", "I agree to the employee registration terms and privacy notice.", false, true)}`
    : customer
    ? `${field("Full name", inp("name", "", "text", 'required minlength="2" maxlength="80" autocomplete="name"'))}${field("Email address", inp("email", authEmail, "email", 'required autocomplete="email"'))}${field("Mobile number", inp("mobile", "", "tel", 'required pattern="[6-9][0-9]{9}" maxlength="10" autocomplete="tel"'))}${field("Date of birth", inp("date_of_birth", "", "date", "required"))}${field("PAN number", inp("pan", "", "text", 'required pattern="[A-Za-z]{5}[0-9]{4}[A-Za-z]" maxlength="10" autocomplete="off" placeholder="ABCDE1234F"'))}${field("Residential address", inp("address", "", "text", 'required maxlength="500" autocomplete="street-address"'))}${field("Customer type", select("customer_type", ["Individual", "Business"], "Individual", "required"))}${passwordField("Password", "password", "new-password")}${passwordField("Confirm password", "confirm_password", "new-password")}`
    : `${employeeField}${field("Full name", inp("name", "", "text", 'required minlength="2" autocomplete="name"'))}${field("Official email", inp("email", authEmail, "email", 'required autocomplete="email"'))}${field("Mobile number", inp("mobile", "", "tel", 'required pattern="[6-9][0-9]{9}" maxlength="10" autocomplete="tel"'))}${passwordField("Password", "password", "new-password")}${passwordField("Confirm password", "confirm_password", "new-password")}`;
  const title = inviteAccept
    ? "Activate Finance & Audit Account"
    : otp
    ? panVerify
      ? "Verify your PAN"
      : "Verify your email"
    : reg
      ? financeAudit
        ? "Register — Finance & Audit Portal"
        : `Register — ${roleName}`
      : reset
        ? "Reset your password"
        : request
          ? "Sign in with a code"
          : `Sign in — ${roleName}`;
  modal(
    title,
    `<p class="modal-intro">${inviteAccept ? "Confirm activation of the account authorized by this one-time invitation. Use your existing registration password after activation." : otp ? panVerify ? "Enter the single-use code sent to the registered or supplied email address. Customer details are shown only after verification." : "Enter the single-use code sent to your email." : reg ? financeAudit ? "Submit employee details for authorized approval. No Finance or Audit account becomes active before approval." : customer ? "Create a customer account for loan applications. We verify PAN ownership by email before creating the account." : "Create an account for the selected portal." : reset ? "Use your saved recovery key to choose a new password." : financeAudit ? "Sign in with your employee ID, official email, and existing secure account credentials." : "Select a portal and sign in with JWT authentication."}</p>` +
      form(
        "authentication",
        inviteAccept
          ? registrationFields
          : `${otp ? loginFields : roleField}${reg ? registrationFields : otp ? "" : `${loginFields}${!otp && !request ? (reset ? `${passwordField("New password", "password", "new-password")}${passwordField("Confirm password", "confirm_password", "new-password")}` : passwordField("Password", "password", "current-password")) : ""}${reset ? field("Recovery key", inp("recovery", "", "text", 'required autocomplete="off"')) : ""}`}`,
        inviteAccept
          ? "Activate account"
          : otp
          ? panVerify
            ? "Verify PAN"
            : "Verify code"
          : reg
            ? financeAudit
              ? "Submit for approval"
              : "Create account"
            : request
              ? "Send email code"
              : reset
                ? "Reset password"
                : "Sign in",
      ) +
      `<div class="auth-alternatives">${mode === "login" ? `${actBtn("auth-register", "Create an account", "user-round-plus")}${actBtn("auth-otp", "Use email OTP", "mail")}${actBtn("auth-reset", "Forgot password?")}` : actBtn("auth-login", "Back to sign in", "arrow-left")}</div>`,
    "SECURE ACCOUNT ACCESS",
  );
  const panInput = document.querySelector('#modal-body [name="pan"]');
  if (panInput) {
    panInput.addEventListener("input", () => {
      panInput.value = panInput.value.replace(/\s+/g, "").toUpperCase();
    });
  }
}
async function applyStart(product) {
  const d = S.data,
    p =
      d.products.find((p) => p.id === product && p.active) ||
      d.products.find((p) => p.active);
  if (!p) {
    toast("There are no active loan products.", true);
    return;
  }
  if (applicationContactTimer) clearTimeout(applicationContactTimer);
  applicationContactTimer = null;
  draft = {
    submissionId: crypto.randomUUID(),
    product: p.id,
    amount: Math.max(p.min, 500000),
    tenure: Math.min(60, p.maxTerm),
    income: d.me.income || 50000,
    obligations: d.me.obligations || 0,
    mobile: d.me.mobile || "",
    email: d.me.email || "",
    employment: d.me.employment || "Salaried",
    employer: d.me.employer || "",
    purpose: "",
    downPayment: Math.round(Math.max(p.min, 500000) * 0.15),
    vehicleCondition: "New",
    vehicleCategory: p.category || "Vehicle",
    vehicleManufacturer: "",
    vehicleModel: "",
    vehicleVariant: "",
    vehicleRegistration: "",
    fatherName: "",
    dateOfBirth: "",
    gender: "",
    maritalStatus: "",
    alternateMobile: "",
    panNumber: "",
    residentialAddress: "",
    state: "",
    district: "",
    city: "",
    pincode: "",
    coApplicantRequired: "No",
    guarantorRequired: "No",
  };
  applicationContactStatus = { sms: null, email: null };
  if (d.role === "Customer" && !d.demo) {
    try {
      const verificationStatus = await api("otp/verification-status/");
      applicationContactStatus = {
        sms: verificationStatus.mobile,
        email: verificationStatus.email,
      };
    } catch (error) {
      toast(error.message, true);
    }
  }
  step = 0;
  applyForm();
}
function applicationOtpDialog(record) {
  if (applicationOtpTimer) clearInterval(applicationOtpTimer);
  const digits = Array.from({ length: 6 }, (_, index) =>
    `<input class="form-control otp-digit" type="text" name="otp${index}" data-otp-digit="${index}" inputmode="numeric" pattern="[0-9]" maxlength="1" autocomplete="${index === 0 ? "one-time-code" : "off"}" aria-label="OTP digit ${index + 1}" required>`,
  ).join("");
  modal(
    "Verify Your Email Address",
    `<div class="otp-verification"><div class="otp-brand">${ic("shield-check", 23)}<strong>POTLA FINANCE SOLUTIONS</strong></div><p class="modal-intro">${esc(record.message || "We have sent a verification code to your registered email address.")} <strong>${esc(record.email || "******")}</strong></p><form data-form="application-otp" data-id="${esc(record.verification_id)}"><div class="otp-digits">${digits}</div><p class="form-help" id="application-otp-expiry-message">OTP expires in <strong id="application-otp-expiry">05:00</strong>.</p><div class="form-error" hidden></div><button class="action-btn btn-navy w-100" type="submit" ${record.status === "pending" ? "" : "disabled"}>Verify Email ${ic("arrow-right", 14)}</button></form><div class="auth-alternatives"><button type="button" class="action-btn btn-lightline" data-act="application-otp-resend" data-id="${esc(record.verification_id)}" id="application-otp-resend">Resend OTP <span id="application-otp-resend-countdown"></span></button><button type="button" class="action-btn btn-lightline" data-act="application-change-email" data-id="${esc(record.verification_id)}">Change Email Address</button></div><button type="button" class="inline-link" data-act="application-restart">Start a new application</button></div>`,
    "SECURE LOAN APPLICATION",
    true,
  );
  const expiresAt = new Date(record.expires_at).getTime();
  const isPending = record.status === "pending";
  let resendIn = Math.max(0, Number(record.resend_after_seconds || 0));
  const updateTimer = () => {
    const expiry = $("#application-otp-expiry");
    const resend = $("#application-otp-resend");
    const resendCountdown = $("#application-otp-resend-countdown");
    if (!expiry || !resend || !resendCountdown) {
      clearInterval(applicationOtpTimer);
      applicationOtpTimer = null;
      return;
    }
    if (isPending) {
      const seconds = Math.max(0, Math.ceil((expiresAt - Date.now()) / 1000));
      expiry.textContent = `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
    } else {
      $("#application-otp-expiry-message").textContent =
        record.status === "expired"
          ? "The OTP has expired. Request a new code to continue."
          : "Request an OTP to continue.";
    }
    resend.disabled = resendIn > 0;
    resendCountdown.textContent = resendIn > 0 ? `(${resendIn}s)` : "";
    if (resendIn > 0) resendIn -= 1;
  };
  updateTimer();
  applicationOtpTimer = setInterval(updateTimer, 1000);
  setTimeout(() => $('[data-otp-digit="0"]')?.focus(), 150);
}
function normalizedContact(channel, value) {
  const raw = String(value || "").trim();
  if (channel === "email") return raw.toLowerCase();
  const phone = raw.replace(/[\s()-]/g, "");
  if (/^[6-9]\d{9}$/.test(phone)) return `+91${phone}`;
  return phone;
}
const APPLICATION_CONTACT_TTL_MS = 5 * 60 * 1000;
function applicationContactFresh(channel) {
  const verification = applicationContactStatus[channel];
  const verifiedAt = Date.parse(verification?.verified_at || "");
  return (
    verification?.status === "verified" &&
    Number.isFinite(verifiedAt) &&
    verifiedAt + APPLICATION_CONTACT_TTL_MS > Date.now()
  );
}
function applicationContactVerified(channel, value) {
  const verification = applicationContactStatus[channel];
  return (
    applicationContactFresh(channel) &&
    normalizedContact(channel, verification.identifier) ===
      normalizedContact(channel, value)
  );
}
function applicationContactControls(channel, value) {
  const verification = applicationContactStatus[channel];
  const identifier = normalizedContact(channel, value);
  const verified = applicationContactVerified(channel, value);
  const sent =
    verification?.status === "pending" &&
    normalizedContact(channel, verification.identifier) === identifier;
  const expired =
    verification?.status === "verified" && !applicationContactFresh(channel);
  const label = channel === "sms" ? "Mobile" : "Email";
  const action = channel;
  const status = verified
    ? "Verified"
    : expired
      ? "Expired"
      : sent
        ? "OTP sent · verification pending"
        : "Pending";
  return `<div class="application-contact-verification"><p>${label} Verification: <strong>${status}</strong></p>${verified ? `<span class="info-note">${ic("circle-check", 16)}<span>${label} verified.</span></span>` : `<button type="button" class="action-btn btn-lightline" data-act="application-send-${action}">${sent || expired ? "Resend" : "Send"} ${label} OTP</button>${sent ? `<div class="form-columns">${field(`${label} OTP`, inp(`${action}Code`, "", "text", 'inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]{6}"'))}<button type="button" class="action-btn btn-navy" data-act="application-verify-${action}">Verify ${label} OTP</button></div>` : ""}`}</div>`;
}
function captureApplicationForm() {
  const formElement = document.querySelector('[data-form="application"]');
  if (!formElement) return;
  for (const [key, value] of new FormData(formElement).entries()) {
    if (key !== "consent") draft[key] = value;
  }
}
function applyForm() {
  const p = byId("products", draft.product);
  const contactsVerified =
    applicationContactVerified("sms", draft.mobile) &&
    applicationContactVerified("email", draft.email);
  const progress = `<div class="wizard-steps">${["Loan details", "Financial details", "Review"].map((l, i) => `<span class="${i <= step ? "on" : ""}"><i>${i < step ? ic("check", 11) : i + 1}</i>${l}</span>`).join("")}</div>`;
  const body =
    step === 0
      ? `<div class="loan-category-picker"><button type="button" class="picked">${ic("car-front", 20)}Vehicle Loan${ic("circle-check", 14)}</button></div>${field(
          "Loan product",
          select(
            "product",
            S.data.products
              .filter((x) => x.active && x.category === p.category && !["Fleet Finance", "Tractor Loan", "Construction Equipment Loan"].includes(x.name))
              .map((x) => [x.id, x.name]),
            p.id,
            'id="apply-product"',
          ),
        )}<div class="form-columns">${field("Requested amount (₹)", num("amount", draft.amount, p.min, p.max), money(p.min) + " – " + money(p.max))}${field("Tenure (months)", num("tenure", draft.tenure, p.minTerm, p.maxTerm), p.minTerm + " – " + p.maxTerm + " months")}</div><div class="estimate-ribbon">${pillIcon("calculator", "blue")}<div><small>Estimated monthly EMI</small><strong id="wizard-emi">${money(emi(draft.amount, p.rate, draft.tenure))}</strong></div><b>${p.rate}% p.a.</b></div><h3 class="form-section-title">Vehicle details</h3><div class="form-columns">${field("Vehicle condition", select("vehicleCondition", ["New", "Used"], draft.vehicleCondition))}${field("Vehicle category", select("vehicleCategory", ["Two-Wheeler", "Three-Wheeler", "Four-Wheeler", "Light Commercial Vehicle", "Heavy Commercial Vehicle", "Goods Transport Vehicle", "Passenger Commercial Vehicle", "Electric Vehicle"], draft.vehicleCategory))}${field("Manufacturer / brand", inp("vehicleManufacturer", draft.vehicleManufacturer, "text", 'required minlength="2" maxlength="100"'))}${field("Vehicle model", inp("vehicleModel", draft.vehicleModel, "text", 'required minlength="2" maxlength="100"'))}${field("Variant", inp("vehicleVariant", draft.vehicleVariant, "text", 'maxlength="100"'))}${field("Registration number", inp("vehicleRegistration", draft.vehicleRegistration, "text", 'maxlength="32"'))}</div>`
      : step === 1
        ? `${heading("Applicant & affordability", "The lending team uses this information to assess vehicle repayment capacity.")}<div class="form-columns">${field("Applicant", inp("applicant", S.data.me.name, "text", "readonly"))}${field("Father / Husband name", inp("fatherName", draft.fatherName, "text", 'required minlength="2" maxlength="120"'))}${field("Date of birth", inp("dateOfBirth", draft.dateOfBirth, "date", "required"))}${field("Gender", select("gender", ["Male", "Female", "Other"], draft.gender))}${field("Marital status", select("maritalStatus", ["Single", "Married", "Separated", "Widowed"], draft.maritalStatus))}${field("Mobile number", inp("mobile", draft.mobile, "tel", 'required pattern="(\\+91)?[6-9][0-9]{9}" maxlength="13"'))}${field("Email address", inp("email", draft.email, "email", 'required autocomplete="email" readonly'))}${field("Alternate mobile", inp("alternateMobile", draft.alternateMobile, "tel", 'pattern="[6-9][0-9]{9}" maxlength="10"'))}${field("PAN number", inp("panNumber", draft.panNumber, "text", 'required pattern="[A-Z]{5}[0-9]{4}[A-Z]{1}" maxlength="10"'))}${field("Residential address", inp("residentialAddress", draft.residentialAddress, "text", 'required maxlength="500"'))}${field("State", inp("state", draft.state, "text", 'required maxlength="80"'))}${field("District", inp("district", draft.district, "text", 'required maxlength="100"'))}${field("City / Town", inp("city", draft.city, "text", 'required maxlength="100"'))}${field("PIN code", inp("pincode", draft.pincode, "text", 'required pattern="[0-9]{6}" maxlength="6"'))}</div>${applicationContactControls("sms", draft.mobile)}${applicationContactControls("email", draft.email)}<h3 class="form-section-title">Employment & finance</h3><div class="form-columns">${field("Employment type", select("employment", ["Salaried", "Self-employed", "Business", "Agriculture", "Transport Operator", "Company applicant", "Retired", "Other"], draft.employment))}${field("Monthly income (₹)", num("income", draft.income, 1, 1e8))}${field("Existing monthly obligations (₹)", num("obligations", draft.obligations, 0, 1e8))}${field("Down payment (₹)", num("downPayment", draft.downPayment || 0, 0, p.max))}</div>${field("Employer or business name", inp("employer", draft.employer, "text", 'required minlength="2" maxlength="120"'))}${field("Loan purpose (optional)", textarea("purpose", draft.purpose, 0, 2))}<div class="form-columns">${field("Co-applicant required?", select("coApplicantRequired", ["No", "Yes"], draft.coApplicantRequired))}${field("Guarantor required?", select("guarantorRequired", ["No", "Yes"], draft.guarantorRequired))}</div>`
        : `<div class="review-heading">${pillIcon("clipboard-check", "mint", 22)}<div><small>APPLICATION REVIEW</small><strong>${esc(p.name)}</strong></div></div>${facts(
            [
              ["Applicant", S.data.me.name],
              ["Amount", money(draft.amount)],
              ["Vehicle", `${draft.vehicleManufacturer} ${draft.vehicleModel} ${draft.vehicleVariant}`.trim()],
              ["Vehicle condition", draft.vehicleCondition],
              ["Annual rate", p.rate + "%"],
              ["Repayment term", draft.tenure + " months"],
              [
                "Estimated monthly EMI",
                money(emi(draft.amount, p.rate, draft.tenure)),
              ],
              ["Processing fee", money((draft.amount * p.fee) / 100)],
              ["Monthly income", money(draft.income)],
              ["Employer", draft.employer],
            ],
          )}${check("consent", "I confirm these details are accurate and authorize the lending team to assess this application. Final terms are subject to approval.", false, true)}`;
  modal(
    "Apply for a loan",
    progress +
      `<form data-form="application">${body}${step === 2 ? `<div class="info-note">${ic(contactsVerified ? "circle-check" : "shield-alert", 16)}<span>Mobile Verification: ${applicationContactVerified("sms", draft.mobile) ? "Verified" : "Pending"} · Email Verification: ${applicationContactVerified("email", draft.email) ? "Verified" : "Pending"} · Application Submission: ${contactsVerified ? "Ready to Submit" : "Locked"}</span></div>` : ""}<div class="form-error" hidden></div><div class="form-actions">${step ? actBtn("apply-back", "Back", "arrow-left") : ""}<button type="submit" class="action-btn btn-navy" ${step === 2 && !contactsVerified ? "disabled" : ""}>${step === 2 ? "Submit Loan Application" : "Continue"}${ic("arrow-right", 14)}</button></div></form>`,
    "LOAN ORIGINATION",
    true,
  );
  if (applicationContactTimer) clearTimeout(applicationContactTimer);
  applicationContactTimer = null;
  if (step === 2) {
    const expiresAt = Object.values(applicationContactStatus)
      .filter(
        (verification) =>
          verification?.status === "verified" &&
          Number.isFinite(Date.parse(verification.verified_at || "")),
      )
      .map(
        (verification) =>
          Date.parse(verification.verified_at) + APPLICATION_CONTACT_TTL_MS,
      );
    const nextExpiry = Math.min(...expiresAt);
    if (Number.isFinite(nextExpiry) && nextExpiry > Date.now()) {
      applicationContactTimer = setTimeout(() => {
        applicationContactTimer = null;
        if (document.querySelector('[data-form="application"]')) applyForm();
      }, nextExpiry - Date.now() + 1);
    }
  }
}
function loanDialog(id, tab = "Overview") {
  const a = byId("applications", id);
  if (!a) return;
  caseTab = tab;
  const d = S.data,
    customer = d.role === "Customer",
    finance = d.role === "Finance Manager",
    sales = d.role === "Sales Officer",
    manager = ["Credit Manager", "Administrator"].includes(d.role),
    officer = ["Loan Officer", "Administrator"].includes(d.role),
    docs = d.documents.filter((x) => x.app === id),
    idx = STAGES.indexOf(a.stage),
    r = a.assessment || {},
    canReview = !customer && !finance && !sales;
  let body = `<div class="case-status">${badge(a.stage)}<small>Submitted ${fmtDate(a.date)}</small></div><div class="case-tabs">${["Overview", ...(!finance ? ["Documents"] : []), "Activity", ...(canReview ? ["Review desk"] : [])].map((t) => `<button class="${t === tab ? "active" : ""}" data-case-tab="${t}" ${attr(id)}>${t}${t === "Documents" ? `<b>${docs.length}</b>` : ""}</button>`).join("")}</div>`;
  if (tab === "Overview") {
    body +=
      `<div class="case-numbers"><div><small>Requested amount</small><strong>${money(a.amount)}</strong></div><div><small>Monthly EMI</small><strong>${money(a.emi)}</strong></div></div>` +
      facts([
        ["Borrower", owner(a.owner)],
        ["Reference", a.id],
        ["Interest / tenure", `${a.rate}% p.a. · ${a.tenure} months`],
        ["Assigned officer", a.officer],
        ["Priority", a.priority],
        ...(!finance
          ? [
              ["Employment", a.employment + " · " + a.employer],
              ["Monthly income", money(a.income)],
            ]
          : []),
        ...(a.recommended
          ? [["Recommended principal", money(a.recommended)]]
          : []),
      ]) +
      note(a.history.at(-1)?.note || "Application received.", "info") +
      `<div class="button-row wrap">${customer || sales ? actBtn("upload", "Upload document", "upload", id) : ""}${canReview ? actBtn("review", "Open review desk", "clipboard-check", id, "btn-navy") : ""}${idx >= 7 ? actBtn("sanction-pdf", "Sanction letter", "download", id) : ""}${a.stage === "Sanctioned" && customer ? actBtn("accept", "Review & accept", "circle-check", id, "btn-navy") : ""}${a.stage === "Returned" && (customer || sales) ? actBtn("resubmit", "Resubmit application", "send", id, "btn-navy") : ""}${a.stage === "Disbursed" && !customer ? actBtn("schedule", "Repayment schedule", "calendar-days", id) : ""}${a.stage === "Accepted" && d.role === "Administrator" ? actBtn("disburse", "Post disbursement", "landmark", id, "btn-navy") : ""}</div>`;
  } else if (tab === "Documents")
    body += docs.length
      ? docs
          .map(
            (x) =>
              `<button class="doc-row" data-act="document" ${attr(x.id)}>${pillIcon("file-text", "lavender")}${cell(x.name, x.category)}${badge(x.status)}</button>`,
          )
          .join("")
      : empty(
          "No documents uploaded",
          "Supporting documents are linked to this application.",
        );
  else if (tab === "Activity") body += history(a.history);
  else {
    body +=
      `<div class="line-heading"><h3>Financial assessment</h3>${badge(r.eligible ? "Eligible" : "Manual review", r.eligible ? "mint" : "amber")}</div><div class="risk-metrics"><div><small>Credit score</small><b>${a.score || "Not recorded"}</b></div><div><small>DTI ratio</small><b>${r.dti ?? "—"}%</b></div><div><small>Risk rating</small>${badge((r.risk || "—") + " risk")}</div></div>` +
      facts([
        ["Loan-to-value ratio", r.ltv == null ? "Not applicable" : r.ltv + "%"],
        ["Monthly capacity", money(r.capacity)],
        ["Suggested principal", money(r.recommended)],
        ["Policy", `Version ${d.policy.version}`],
      ]);
    if (
      officer &&
      [
        "Submitted",
        "Document verification",
        "KYC verification",
        "Credit assessment",
        "Eligibility assessment",
        "Returned",
      ].includes(a.stage)
    ) {
      body += `<div class="review-box">${heading("Officer recommendation")}${form("advance", `<div class="form-columns">${field("Verified credit score", num("score", a.score || "", 300, 900))}${field("Recommended amount (₹)", num("recommended", r.recommended || a.amount, 1, a.amount))}</div>${field("Review remarks", textarea("note", "", 4, 2))}`, a.stage === "Eligibility assessment" ? "Forward for approval" : "Complete check & continue", "", attr(id))}</div>`;
    }
    if (
      manager &&
      [
        "Awaiting decision",
        "Credit assessment",
        "Eligibility assessment",
      ].includes(a.stage)
    ) {
      const choices =
        ["Approved", "Returned", "Rejected"];
      body += `<div class="review-box">${heading("Credit decision")}${form("decision", field("Decision", select("decision", choices, choices[0], 'id="credit-decision"')) + `<div id="approval-fields" class="form-columns three" ${choices[0] !== "Approved" ? "hidden" : ""}>${field("Approved amount (₹)", num("amount", a.recommended || a.amount, 1, a.amount))}${field("Rate (%)", num("rate", a.rate, 0.1, 48, 0.01))}${field("Tenure (months)", num("tenure", a.tenure, 1, 360))}</div>` + field("Decision rationale", textarea("note", "", 4, 2)), "Record credit decision", "", attr(id))}</div>`;
    }
    if (manager && a.stage === "Approved")
      body += form(
        "sanction",
        field(
          "Sanction terms",
          textarea(
            "terms",
            "Monthly reducing-balance instalments. Disbursement requires customer acceptance and verified bank settlement.",
            10,
          ),
        ) +
          note(
            "The customer has 30 days to accept the issued sanction.",
            "clock-3",
          ),
        "Issue sanction letter",
        "review-box",
        attr(id),
      );
    if (officer) {
      const os = d.profiles.filter(
        (p) => p.role === "Loan Officer" && p.active,
      );
      body += `<details class="review-details"><summary>Assignment & priority${ic("chevron-down", 14)}</summary>${form(
        "assign",
        field(
          "Assigned officer",
          select(
            "officer",
            os.map((p) => p.name),
            a.officer,
          ),
        ) +
          field(
            "Priority",
            select("priority", ["Normal", "High", "Urgent"], a.priority),
          ),
        "Save assignment",
        "",
        attr(id),
      )}</details>`;
    }
    body += `<details class="review-details"><summary>Request a missing document${ic("chevron-down", 14)}</summary>${form("request-document", field("Document type", select("category", DOCS)) + field("Message to customer", textarea("note", "", 5, 2)), "Send document request", "", attr(id))}</details><details class="review-details"><summary>Internal review note${ic("chevron-down", 14)}</summary>${form("notes", field("Private note", textarea("note", "", 3, 2)), "Save internal note", "", attr(id))}</details>`;
  }
  modal(a.product, body, a.id, true);
}
function product(id) {
  const p = byId("products", id),
    d = S.data;
  if (!p) return;
  modal(
    p.name,
    `<div class="review-heading">${pillIcon("car-front", "lavender", 23)}<p>${esc(p.description)}</p></div>` +
      facts([
        ["Annual interest", p.rate + "% p.a."],
        ["Amount range", money(p.min) + " – " + money(p.max)],
        ["Tenure", p.minTerm + " – " + p.maxTerm + " months"],
        ["Processing fee", p.fee + "%"],
        ["Repayment", "Monthly reducing-balance EMI"],
        ["Product version", "Version " + p.version],
      ]) +
      heading("Eligibility criteria") +
      `<ul class="checks"><li>${ic("check", 13)}Monthly income from ${money(d.policy.minIncome)}</li><li>${ic("check", 13)}Credit score of ${d.policy.minScore} or higher</li><li>${ic("check", 13)}DTI no more than ${d.policy.maxDti}%</li></ul>` +
      note(
        "PAN, identity, address, income, bank, vehicle quotation, insurance and RC documents.",
        "file-text",
      ) +
      `<div class="button-row wrap">${d.role === "Customer" ? actBtn("apply", "Apply for this product", "arrow-right", id, "btn-navy") : ""}${d.role === "Administrator" ? actBtn("product-edit", "Edit product", "settings-2", id) : ""}${["Administrator", "Credit Manager"].includes(d.role) ? actBtn("proposal", "Propose pricing", "sliders-horizontal", id) : ""}</div>`,
    "LOAN PRODUCT",
  );
}
function productEdit(id) {
  const p = byId("products", id) || {
    name: "",
    description: "",
    category: "POTLA Auto Loan",
    min: 100000,
    max: 50000000,
    minTerm: 6,
    maxTerm: 300,
    rate: 8.5,
    fee: 0.5,
    active: true,
  };
  modal(
    id ? "Configure loan product" : "Create loan product",
    form(
      "product",
      field(
        "Product name",
        inp("name", p.name, "text", 'required minlength="3" maxlength="100"'),
      ) +
        field(
          "Description",
          inp("description", p.description, "text", 'required maxlength="300"'),
        ) +
        `<div class="form-columns">${field("Category", select("category", ["POTLA Auto Loan"], p.category))}${field("Annual rate (%)", inp("rate", p.rate, "number", `required min="0.1" max="48" step="0.01" ${id ? "readonly" : ""}`))}${field("Processing fee (%)", inp("fee", p.fee, "number", `required min="0" max="12" step="0.01" ${id ? "readonly" : ""}`))}${field("Minimum amount (₹)", num("min", p.min, 1000, 1e9))}${field("Maximum amount (₹)", num("max", p.max, 1000, 1e9))}${field("Minimum term (months)", num("minTerm", p.minTerm, 1, 360))}${field("Maximum term (months)", num("maxTerm", p.maxTerm, 1, 360))}</div>` +
        check("active", "Available for applications", p.active) +
        (id
          ? note(
              "Existing product rates and fees are changed through a separately approved pricing proposal.",
              "shield-check",
            )
          : ""),
      "Save product",
      "",
      attr(id),
    ),
    "PRODUCT CONFIGURATION",
    true,
  );
}
function upload(app = "", replace = "") {
  const d = S.data;
  if (!d.applications.length) {
    modal(
      "Upload document",
      empty(
        "Apply for a loan first",
        "Each document belongs to a loan application.",
      ) + actBtn("apply", "Start an application", "plus", "", "btn-navy"),
    );
    return;
  }
  const old = byId("documents", replace);
  modal(
    replace ? "Replace document" : "Upload a document",
    form(
      "upload",
      field(
        "Loan application",
        select(
          "app",
          d.applications.map((a) => [a.id, a.product + " · " + a.id]),
          app,
        ),
      ) +
        field(
          "Document category",
          select("category", DOCS, old?.category || DOCS[0]),
        ) +
        `<label class="file-drop">${pillIcon("upload", "blue", 25)}<strong id="file-label">Choose a file to upload</strong><small>PDF, JPEG, or PNG · Maximum 3 MB</small><input type="file" name="file" accept="application/pdf,image/png,image/jpeg" required></label>` +
        note(
          "Your file is checked on the server and is not stored in a public directory.",
          "lock-keyhole",
        ),
      "Upload securely",
      "",
      `data-replace="${esc(replace)}"`,
    ),
    "PRIVATE DOCUMENT VAULT",
  );
}
function documentDetail(id) {
  const x = byId("documents", id);
  if (!x) return;
  const d = S.data;
  modal(
    "Document details",
    `<div class="review-heading">${pillIcon("file-text", "lavender", 22)}${cell(x.name, x.category)}</div>` +
      facts([
        ["Application", x.app],
        ["Uploaded", fmtDate(x.date)],
        ["File size", Math.ceil(x.size / 1024) + " KB"],
        ["Verification", x.status],
      ]) +
      note(x.note || "Awaiting review.", "info") +
      `<div class="button-row">${actBtn("file-download", x.sample ? "Download sample file" : "Download file", "download", id)}${d.role === "Customer" ? actBtn("reupload", "Re-upload", "upload", id) : ""}</div>` +
      (["Sales Officer", "Loan Officer", "Credit Manager", "Administrator"].includes(d.role)
        ? `<div class="review-box">${heading(d.role === "Sales Officer" ? "Sales document verification" : "Loan Officer / credit verification")}${form("verify-document", field("Verification result", select("status", d.role === "Sales Officer" ? ["Sales verified", "Re-upload required"] : ["Verified", "Re-upload required"])) + field(d.role === "Sales Officer" ? "Verification remarks" : "Review remarks", textarea("note", "", 2, 2)), d.role === "Sales Officer" ? "Verify & send to Loan Officer" : "Record verification", "", attr(id))}</div>`
        : "") +
      heading("Verification history") +
      history(x.history),
    "DOCUMENT " + x.id,
  );
}
function payDialog(a) {
  const amount = Math.min(
      a.emi,
      a.outstanding + Math.round((a.outstanding * a.rate) / 1200),
    ),
      d = S.data,
      demoCheckout = d.demo && d.paymentsEnabled;
  modal(
    "Make an EMI payment",
    `<div class="payment-display">${pillIcon("wallet", "blue", 24)}<small>MONTHLY INSTALMENT</small><h3>${money(amount)}</h3><p>${esc(a.product)}</p></div>` +
      facts([
        ["Account", a.id],
        ["Due date", fmtDate(a.due)],
        ["Outstanding principal", money(a.outstanding)],
      ]) +
      note(
        demoCheckout
          ? "DEMO MODE: Razorpay Test Checkout simulates your EMI payment to POTLA. No real money is charged."
          : d.demo
            ? "Demo payment: the sample ledger updates, but no money is transferred."
            : d.paymentsEnabled
              ? "Complete payment in the provider’s secure hosted checkout."
              : "Live checkout is not configured. Contact your finance team for verified bank-transfer instructions.",
        "shield-check",
        "warm",
      ) +
      (demoCheckout
        ? actBtn(
            "checkout",
            "Open Razorpay Test Checkout",
            "lock-keyhole",
            a.id,
            "btn-navy",
          )
        : d.demo
            ? form(
                "pay",
                check(
                  "confirm",
                  "I confirm the demo instalment payment.",
                  false,
                  true,
                ),
                "Confirm payment",
                "",
                attr(a.id),
              )
            : d.paymentsEnabled
              ? actBtn(
                  "checkout",
                  "PROCEED TO PAYMENT",
                  "lock-keyhole",
                  a.id,
                  "btn-navy",
                )
              : " "),
    "LOAN SERVICING",
  );
}
function receipt(id) {
  const p = byId("payments", id);
  if (!p) return;
  const demoReceipt = S.data?.demo;
  const demoReceiptNote = String(p.method || "").startsWith("Razorpay Test")
    ? "Razorpay Test Mode sample only. No real funds were moved."
    : "Sample workspace payment only. No real funds were moved.";
  modal(
    demoReceipt ? "DEMO payment receipt" : "Payment receipt",
    `<div class="payment-display success">${pillIcon("circle-check", "mint", 27)}<small>${demoReceipt ? "PAYMENT SUCCESSFUL · DEMO" : "PAYMENT SUCCESSFUL"}</small><h3>${money(p.amount)}</h3><p>${esc(p.product)}</p></div>` +
      facts([
        ["Receipt", p.id],
        ["Account", p.app],
        ["Received", fmtDate(p.date)],
        ["Payment method", p.method],
        ["Principal", money(p.principal)],
        ["Interest", money(p.interest)],
      ]) +
      (demoReceipt
        ? note(demoReceiptNote, "flask-conical", "warm")
        : "") +
      actBtn(
        "receipt-pdf",
        "Download PDF receipt",
        "download",
        id,
        "btn-navy w-100",
      ),
    "REPAYMENT CONFIRMATION",
  );
}
let customerPdfPreviewUrl = "";
document
  .getElementById("work-modal")
  ?.addEventListener("hidden.bs.modal", () => {
    if (customerPdfPreviewUrl) URL.revokeObjectURL(customerPdfPreviewUrl);
    customerPdfPreviewUrl = "";
  });
function customerDocumentPath(kind, id) {
  const encodedId = encodeURIComponent(id);
  if (S.data?.demo) {
    if (kind === "sanction") return reportUrl("sanction", id, "pdf");
    if (kind === "schedule") return reportUrl("schedule", id, "pdf");
  }
  if (kind === "sanction")
    return `loans/${encodedId}/sanction-letter/`;
  if (kind === "schedule")
    return `lms/customer/accounts/${encodedId}/repayment-schedule/pdf/`;
  throw new Error("Unknown customer document type.");
}
async function previewCustomerPdf(kind, id) {
  const path = customerDocumentPath(kind, id);
  const blob = await api(path, "GET", null, { blob: true });
  if (customerPdfPreviewUrl) URL.revokeObjectURL(customerPdfPreviewUrl);
  customerPdfPreviewUrl = URL.createObjectURL(blob);
  modal(
    kind === "sanction" ? "Official Sanction Letter" : "EMI Repayment Schedule",
    `<iframe title="${kind === "sanction" ? "Official sanction letter" : "EMI repayment schedule"}" src="${customerPdfPreviewUrl}" style="display:block;width:100%;height:min(72vh,850px);border:1px solid #dfe5ec;border-radius:8px"></iframe><div class="button-row wrap">${actBtn("customer-document-print", "Print", "printer", id, "btn-navy")}${actBtn(kind === "sanction" ? "customer-sanction-download" : "customer-schedule-download", "Download PDF", "download", id)}<button type="button" class="action-btn btn-lightline" data-bs-dismiss="modal">Close</button></div>`,
    "POTLA FINANCE SOLUTIONS",
    true,
  );
  const printButton = $("#modal-body [data-act='customer-document-print']");
  if (printButton) printButton.dataset.documentKind = kind;
}
async function printCustomerPdf(kind, id) {
  const blob = await api(customerDocumentPath(kind, id), "GET", null, {
    blob: true,
  });
  const url = URL.createObjectURL(blob);
  const frame = document.createElement("iframe");
  frame.setAttribute("aria-hidden", "true");
  frame.style.cssText =
    "position:fixed;width:0;height:0;border:0;right:0;bottom:0";
  frame.onload = () => {
    frame.contentWindow.focus();
    frame.contentWindow.print();
    setTimeout(() => {
      frame.remove();
      URL.revokeObjectURL(url);
    }, 60000);
  };
  frame.src = url;
  document.body.append(frame);
}
async function ensureRazorpayCheckout() {
  if (window.Razorpay) return;
  await new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://checkout.razorpay.com/v1/checkout.js";
    script.onload = resolve;
    script.onerror = () =>
      reject(
        new Error(
          "Secure checkout could not load. No payment has been taken.",
        ),
      );
    document.head.append(script);
  });
}
async function refreshCustomerEMIData() {
  const [schedule, history] = await Promise.all([
    api("/api/customer/emi-schedule/"),
    api("/api/customer/payment-history/"),
  ]);
  S.customerEMISchedules = schedule.results || [];
  S.customerEMIPayments = history.results || [];
  window.dispatchEvent(new Event("lendora:render"));
}
function confirmCustomerEMI(accountNumber, installmentNumber) {
  const account = (S.customerEMISchedules || []).find(
    (item) => item.account_number === accountNumber,
  );
  const installment = account?.schedule?.find(
    (item) => Number(item.installment_number) === Number(installmentNumber),
  );
  if (!account || !installment?.payable) {
    toast("This EMI is no longer available for payment. Refresh the schedule.", true);
    return;
  }
  const amount =
    Number(installment.emi_amount) -
    Number(installment.paid_amount || 0) +
    Number(installment.late_payment_charges || 0);
  modal(
    "Confirm EMI payment",
    `<p class="modal-intro">Review the loan account and amount before opening Razorpay Checkout.</p>` +
      facts([
        ["Loan account", account.account_number],
        ["EMI number", `#${installment.installment_number}`],
        ["Due date", fmtDate(installment.due_date)],
        ["EMI amount", money(amount)],
        ["Currency", "INR"],
      ]) +
      `<div class="button-row"><button type="button" class="action-btn btn-lightline" data-bs-dismiss="modal">Cancel</button><button type="button" class="action-btn btn-navy" data-act="customer-emi-proceed" data-account="${esc(account.account_number)}" data-installment="${esc(installment.installment_number)}">PROCEED TO PAYMENT${ic("arrow-right", 14)}</button></div>`,
    "SECURE RAZORPAY TEST CHECKOUT",
  );
}
async function startCustomerEMICheckout(accountNumber, installmentNumber) {
  try {
    const idempotencyKey = window.crypto?.randomUUID
      ? window.crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    const order = await api("/api/payments/emi/create-order/", "POST", {
      account_number: accountNumber,
      installment_number: Number(installmentNumber),
      idempotency_key: idempotencyKey,
    });
    await ensureRazorpayCheckout();
    let paymentHandled = false;
    let paymentFailed = false;
    const checkout = new window.Razorpay({
      key: order.key,
      order_id: order.order_id,
      amount: order.amount,
      currency: order.currency,
      name: "POTLA Finance Solutions",
      description: `EMI #${order.installment_number} · ${order.loan_account}`,
      prefill: order.customer,
      notes: { loan_account: order.loan_account },
      retry: { enabled: true },
      theme: { color: "#1b3558" },
      handler: async (proof) => {
        paymentHandled = true;
        try {
          const result = await api("/api/payments/emi/verify/", "POST", proof);
          if (result.status === "SUCCESS") {
            try {
              await refreshCustomerEMIData();
            } catch (error) {
              toast("Payment verified, but the schedule refresh failed: " + error.message, true);
            }
            modal(
              "EMI payment successful",
              facts([
                ["Loan account", order.loan_account],
                ["EMI number", `#${order.installment_number}`],
                ["Amount paid", money(order.amount / 100)],
                ["Receipt", result.receipt_number],
              ]) +
                `<button type="button" class="action-btn btn-navy" data-act="customer-emi-receipt" data-id="${esc(result.payment_id)}">Download PDF receipt${ic("download", 14)}</button>`,
              "PAYMENT VERIFIED",
            );
          } else {
            try {
              await refreshCustomerEMIData();
            } catch (error) {
              toast("Payment status is pending and schedule refresh failed: " + error.message, true);
            }
            toast(
              result.message ||
                "Payment verification is in progress. Check payment history before retrying.",
            );
          }
        } catch (error) {
          toast(
            "Payment verification is still in progress. Check payment history before retrying. " +
              error.message,
            true,
          );
        }
      },
      modal: {
        ondismiss: () => {
          if (!paymentHandled && !paymentFailed)
            toast("Payment cancelled. Your EMI is unchanged; you can retry.");
        },
      },
    });
    checkout.on("payment.failed", async (response) => {
      paymentFailed = true;
      const message = response?.error?.description;
      const failedPaymentId = response?.error?.metadata?.payment_id;
      if (failedPaymentId) {
        try {
          await api("/api/payments/emi/failed/", "POST", {
            razorpay_order_id: order.order_id,
            razorpay_payment_id: failedPaymentId,
          });
          await refreshCustomerEMIData();
        } catch (error) {
          toast("Could not record the failed attempt: " + error.message, true);
        }
      }
      toast(
        message
          ? "Payment failed: " + message
          : "Payment failed. Your EMI is unchanged; you can retry.",
        true,
      );
    });
    checkout.open();
  } catch (error) {
    toast(error.message, true);
  }
}
function schedule(id) {
  const a = byId("applications", id);
  if (!a) return;
  let bal =
    a.stage === "Disbursed" || a.stage === "Repaid" ? a.outstanding : a.amount;
  const rows = [];
  const start = new Date(a.due);
  for (let i = 0; bal > 0 && i < 480; i++) {
    const intr = Math.round((bal * a.rate) / 1200),
      pr = Math.min(bal, Math.max(1, a.emi - intr));
    bal -= pr;
    const date = new Date(start);
    date.setUTCDate(1);
    date.setUTCMonth(date.getUTCMonth() + i);
    const last = new Date(
      Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0),
    );
    date.setUTCDate(Math.min(start.getUTCDate(), last.getUTCDate()));
    rows.push([
      fmtDate(date),
      money(pr),
      money(intr),
      money(pr + intr),
      money(bal),
    ]);
  }
  modal(
    "Repayment schedule",
    chip(a) +
      `<div class="line-heading"><span class="form-help">${rows.length} scheduled instalments</span><div class="button-row">${actBtn("schedule-pdf", "PDF", "download", id)}${actBtn("schedule-xlsx", "Excel", "file-spreadsheet", id)}</div></div><div class="schedule-scroll">${table(["Due date", "Principal", "Interest", "EMI", "Balance"], rows)}</div>`,
    "LOAN MANAGEMENT",
    true,
  );
}
function userEdit(id) {
  const p = byId("profiles", id) || {
    name: "",
    email: "",
    role: "Customer",
    branch: S.data.policy.branch,
    active: true,
  };
  modal(
    id ? "Manage user" : "Create user",
    form(
      "user",
      field(
        "Full name",
        inp("name", p.name, "text", 'required minlength="2"'),
      ) +
        field(
          "Email address",
          inp("email", p.email, "email", `required ${id ? "readonly" : ""}`),
        ) +
        `<div class="form-columns">${field("Role", select("role", S.data.allowedRoles || ROLES, p.role))}${field("Branch", inp("branch", p.branch, "text", "required"))}${field("Department", inp("department", p.department || "Lending operations"))}</div>` +
        (!S.data.demo && !id
          ? field(
              "Temporary password",
              inp("password", "", "password", 'required minlength="10"'),
            )
          : "") +
        check("active", "Account active", p.active) +
        note(
          "The server checks the current role on every request. Permission changes are audited.",
          "shield-check",
        ),
      "Save user",
      "",
      attr(id),
    ),
    "ACCESS CONTROL",
  );
}
function propose(id = "", kind = "Product pricing") {
  const p = byId("products", id) || S.data.products[0],
    d = S.data;
  if (!p) return;
  modal(
    "Propose a configuration change",
    form(
      "proposal",
      field(
        "Change type",
        select(
          "kind",
          ["Product pricing", "Credit policy"],
          kind,
          'id="proposal-kind"',
        ),
      ) +
        (kind === "Product pricing"
          ? field(
              "Loan product",
              select(
                "target",
                d.products.map((p) => [p.id, p.name]),
                p.id,
                'id="proposal-product"',
              ),
            ) +
            `<div class="form-columns">${field("New rate (%)", num("rate", p.rate, 0.1, 48, 0.01))}${field("New processing fee (%)", num("fee", p.fee, 0, 12, 0.01))}</div>`
          : `<div class="form-columns">${[
              ["Minimum score", "minScore", 300, 900],
              ["Monthly income floor (₹)", "minIncome", 1, 1e7],
              ["Maximum DTI (%)", "maxDti", 1, 90],
              ["Maximum LTV (%)", "maxLtv", 1, 100],
            ]
              .map(([l, n, min, max]) =>
                field(l, num(n, d.policy[n], min, max)),
              )
              .join("")}</div>`) +
        field(
          "Effective date",
          inp("effectiveOn", iso(), "date", `required min="${iso()}"`),
        ) +
        field("Business justification", textarea("reason", "", 5, 2)) +
        note(
          "An independent credit manager or administrator must approve this proposal. Existing loan agreements keep their original terms.",
          "shield-check",
        ),
      "Submit for approval",
    ),
    "POLICY GOVERNANCE",
  );
}
function proposalReview(id) {
  const g = S.data.governance?.find((g) => g.id === id);
  if (!g) return;
  modal(
    "Configuration review",
    `<div class="line-heading"><h3>${esc(g.label)}</h3>${badge(g.state)}</div>` +
      facts([
        ["Submitted by", g.makerName],
        ["Effective date", fmtDate(g.effectiveOn)],
        ...Object.keys(g.proposed).map((k) => [
          k,
          `${g.previous[k]} → ${g.proposed[k]}`,
        ]),
      ]) +
      note(g.reason, "file-text") +
      (g.state === "Awaiting approval" && g.maker !== S.data.me.id
        ? form(
            "proposal-review",
            field(
              "Decision",
              select("operation", [
                ["approve", "Approve change"],
                ["reject", "Reject proposal"],
              ]),
            ) + field("Review rationale", textarea("note", "", 4, 2)),
            "Record review",
            "",
            attr(id),
          )
        : note(
            g.maker === S.data.me.id
              ? "A different authorized reviewer must decide on your proposal."
              : "This proposal has been reviewed.",
            "shield-check",
          )) +
      heading("Change history") +
      history(g.history),
    "CHANGE " + g.id,
  );
}
function ticket(id) {
  const t = byId("tickets", id);
  if (!t) {
    modal(
      "Raise a support request",
      form(
        "ticket-new",
        field(
          "Category",
          select("category", [
            "Loan application",
            "Payment support",
            "Document verification",
            "Account & KYC",
            "Complaint",
            "General query",
          ]),
        ) +
          field(
            "Subject",
            inp(
              "subject",
              "",
              "text",
              'required minlength="3" maxlength="120"',
            ),
          ) +
          field("How can we help?", textarea("description", "", 5, 4)),
        "Submit request",
      ),
      "CUSTOMER SUPPORT",
    );
    return;
  }
  modal(
    t.subject,
    `<div class="case-status">${badge(t.status)}<small>${esc(t.id)} · ${esc(t.category)}</small></div><div class="conversation">${t.messages.map((m) => `<div class="${m.author === S.data.me.name ? "own" : ""}"><small>${esc(m.author)} · ${fmtDate(m.date)}</small><p>${esc(m.text)}</p></div>`).join("")}</div>` +
      form(
        "reply",
        field("Add a message", textarea("text", "", 1, 3)) +
          check("resolve", "Mark this request resolved"),
        "Send reply",
        "",
        attr(id),
      ),
    "SUPPORT CONVERSATION",
  );
}
function financeDialog(action, id) {
  const d = S.data,
    a = byId("applications", id);
  if (action === "disburse" && a) {
    modal(
      "Post a disbursement",
      chip(a) +
        facts([
          ["Accepted principal", money(a.recommended || a.amount)],
          ["Monthly EMI", money(a.emi)],
          ["Interest / tenure", a.rate + "% · " + a.tenure + " months"],
        ]) +
        form(
          "disburse",
          field(
            "Settled bank transfer reference",
            inp(
              "bankReference",
              d.demo ? "DEMO-OUT-" + a.id : "",
              "text",
              'required minlength="6" maxlength="80"',
            ),
          ) +
            field(
              "Transfer date",
              inp("settledOn", iso(), "date", `required max="${iso()}"`),
            ) +
            check(
              "fundsTransferred",
              d.demo
                ? "I confirm this sample disbursement."
                : "I verified the completed external bank transfer.",
              false,
              true,
            ) +
            note(
              "This creates a loan account and repayment schedule. It does not initiate an outbound bank transfer.",
              "landmark",
            ),
          "Confirm disbursement",
          "",
          attr(id),
        ),
      "FINANCE OPERATIONS",
    );
    return;
  }
  if (action === "collect" && a) {
    modal(
      "Collection account",
      chip(a) +
        facts([
          ["Outstanding principal", money(a.outstanding)],
          ["Instalment due", money(a.emi)],
          ["Due date", fmtDate(a.due)],
        ]) +
        `<div class="button-row wrap">${actBtn("bank-receive", "Record bank payment", "banknote", id, "btn-navy")}${actBtn("follow-up", "Add follow-up", "calendar-days", id)}${actBtn("remind", "Send reminder", "bell", id)}${actBtn("schedule", "Schedule", "notebook-tabs", id)}</div>`,
      "REPAYMENT MONITORING",
    );
    return;
  }
  if (action === "bank-receive" && a) {
    modal(
      "Record confirmed bank credit",
      chip(a) +
        form(
          "bank-receive",
          field(
            "Bank reference",
            inp(
              "bankReference",
              d.demo ? "DEMO-IN-" + a.id + "-" + iso(a.due) : "",
              "text",
              'required minlength="6" maxlength="80"',
            ),
          ) +
            `<div class="form-columns">${field("Confirmed amount (₹)", num("amount", Math.min(a.emi, a.outstanding + Math.round((a.outstanding * a.rate) / 1200)), 0.01, 1e9, 0.01))}${field("Credit date", inp("settledOn", iso(), "date", `required max="${iso()}"`))}</div>` +
            check(
              "confirmed",
              "I verified the incoming credit. This payment has not already been posted.",
              false,
              true,
            ),
          "Post confirmed payment",
          "",
          attr(id),
        ),
      "FINANCE OPERATIONS",
    );
    return;
  }
  if (action === "follow-up" && a) {
    modal(
      "Schedule a follow-up",
      form(
        "follow-up",
        field(
          "Follow-up date",
          inp("followUpOn", iso(), "date", `required min="${iso()}"`),
        ) + field("Internal note", textarea("note", "", 5, 3)),
        "Schedule follow-up",
        "",
        attr(id),
      ),
      "ACCOUNT " + id,
    );
    return;
  }
  if (action === "bank-import") {
    importRows = [];
    modal(
      "Import bank credits",
      `<p class="modal-intro">Upload a UTF-8 CSV with up to 200 gross bank credits. Columns: <code>bank_reference,receipt_id,amount,settled_on</code>. Leave the receipt blank when unknown.</p>` +
        form(
          "bank-import",
          `<label class="file-drop">${pillIcon("file-spreadsheet", "mint", 24)}<strong>Choose a bank statement CSV</strong><small>Maximum 300 KB</small><input required type="file" name="csv" accept=".csv,text/csv" id="csv-upload"></label><div id="import-preview"></div>` +
            note(
              "An invalid row rejects the whole batch. Reconciliation never changes a loan balance.",
              "list-checks",
            ),
          "Import bank entries",
        ) +
        actBtn("csv-template", "Download template", "download"),
      "BANK RECONCILIATION",
      true,
    );
    return;
  }
  const e = d.finance?.entries.find((e) => e.id === id);
  if (action === "bank-review" && e) {
    const closed = ["Matched", "Excluded"].includes(e.status);
    modal(
      "Bank entry review",
      facts([
        ["Bank reference", e.reference],
        ["Gross amount", money(e.amount)],
        ["Settled on", fmtDate(e.settledOn)],
        ["Original receipt", e.originalReceipt || "Not supplied"],
        ["Status", e.status],
      ]) +
        note(e.reason) +
        form(
          "bank-review",
          field(
            "Action",
            select(
              "operation",
              closed
                ? [["reopen", "Reopen for review"]]
                : [
                    ["match", "Match existing receipt"],
                    ["exclude", "Exclude non-loan credit"],
                  ],
            ),
          ) +
            (!closed
              ? field(
                  "Matching receipt",
                  select("receipt", [
                    ["", "Choose a receipt"],
                    ...d.payments
                      .filter(
                        (p) =>
                          p.amount === e.amount &&
                          p.date.slice(0, 10) <= e.settledOn &&
                          !d.finance.entries.some(
                            (x) =>
                              x.id !== id &&
                              x.receipt === p.id &&
                              x.status === "Matched",
                          ),
                      )
                      .map((p) => [p.id, p.id + " · " + p.app]),
                  ]),
                )
              : "") +
            field("Review reason", textarea("note", "", 5, 2)),
          "Save review",
          "",
          attr(id),
        ) +
        history(e.history),
      "SETTLEMENT " + e.id,
    );
  }
}
export async function action(name, id = "", el = null) {
  const d = S.data;
  if (
    name === "application-send-sms" ||
    name === "application-send-email" ||
    name === "application-verify-sms" ||
    name === "application-verify-email"
  ) {
    captureApplicationForm();
    const channel = name.endsWith("sms") ? "sms" : "email";
    const field = channel === "sms" ? "mobile" : "email";
    const identifier = normalizedContact(channel, draft[field]);
    if (!identifier) throw new Error(`Enter a valid ${field} before verification.`);
    if (name.startsWith("application-send-")) {
      const result = await api(`otp/send-${channel}/`, "POST", {
        [field]: draft[field],
      });
      applicationContactStatus[channel] = {
        status: result.status,
        identifier,
        verified_at: null,
      };
      applyForm();
      toast(result.message);
      return;
    }
    const codeInput = document.querySelector(
      `[data-form="application"] [name="${channel}Code"]`,
    );
    const code = String(codeInput?.value || "").trim();
    if (!/^\d{6}$/.test(code))
      throw new Error("Enter the 6-digit verification code.");
    const result = await api(`otp/verify-${channel}/`, "POST", {
      [field]: draft[field],
      code,
    });
    applicationContactStatus[channel] = {
      status: result.status,
      identifier,
      verified_at: result.verified_at,
    };
    applyForm();
    toast(result.message);
    return;
  }
  if (name === "advance-emi-pay") {
    const account = S.advanceEMILoans.find(
      (item) => item.account_number === S.advanceEMIAccount,
    );
    const installmentNumbers = S.advanceEMISelected || [];
    if (!account || !installmentNumbers.length)
      throw new Error("Select at least one eligible future EMI.");
    const summary = await api("advance-emi/calculate/", "POST", {
      account_number: account.account_number,
      installment_numbers: installmentNumbers,
    });
    const random = new Uint32Array(4);
    window.crypto.getRandomValues(random);
    const idempotencyKey =
      "ADV-" + Array.from(random, (value) => value.toString(16)).join("");
    const order = await api("advance-emi/initiate/", "POST", {
      account_number: account.account_number,
      installment_numbers: installmentNumbers,
      idempotency_key: idempotencyKey,
    });
    await ensureRazorpayCheckout();
    let paymentHandled = false;
    const checkout = new window.Razorpay({
      key: order.key,
      order_id: order.order_id,
      amount: order.amount,
      currency: order.currency,
      name: "Potla LOS & LMS",
      description: `${summary.selected_emi_count} advance EMI payment(s)`,
      prefill: { name: d.me.name, email: d.me.email },
      theme: { color: "#1b3558" },
      handler: async (proof) => {
        paymentHandled = true;
        try {
          const result = await api("advance-emi/confirm/", "POST", proof);
          toast(result.message);
          window.dispatchEvent(new Event("lendora:update"));
          await download(
            `advance-emi/receipt/${result.payment_id}/`,
            `${result.receipt_number || "advance-emi-receipt"}.pdf`,
          );
        } catch (error) {
          toast(
            "Payment confirmation is pending. Check payment history before retrying. " +
              error.message,
            true,
          );
        }
      },
      modal: {
        ondismiss: async () => {
          if (paymentHandled) return;
          try {
            await api("advance-emi/cancel/", "POST", {
              payment_id: order.payment_id,
            });
            toast("Payment request cancelled; no installment was marked paid.");
            window.dispatchEvent(new Event("lendora:update"));
          } catch (error) {
            toast(
              "Payment status could not be finalized. Check payment history before retrying. " +
                error.message,
              true,
            );
          }
        },
      },
    });
    checkout.on("payment.failed", () =>
      toast(
        "The gateway reported a failed attempt. Your EMI schedule is unchanged until the server verifies the result.",
        true,
      ),
    );
    checkout.open();
    return;
  }
  if (name === "advance-emi-receipt") {
    await download(
      `advance-emi/receipt/${encodeURIComponent(id)}/`,
      `advance-emi-receipt-${encodeURIComponent(id)}.pdf`,
    );
    return;
  }
  if (name === "fda-registration-review") {
    const operation = el?.dataset.operation;
    if (!["approve", "reject", "invite"].includes(operation)) return;
    const verb =
      operation === "invite"
        ? "issue a one-time invitation for"
        : operation === "approve"
          ? "approve"
          : "reject";
    if (!window.confirm(`Are you sure you want to ${verb} this employee request?`))
      return;
    const result = await api(
      `finance-audit/registrations/${encodeURIComponent(id)}/${operation}/`,
      "POST",
      {},
    );
    if (operation === "invite") {
      modal(
        "One-time invitation issued",
        `<p class="modal-intro">${esc(result.message)}</p><p class="form-help">Share this link only with the employee at the registered email address. It expires in 48 hours, works once, and requires the password they chose when registering.</p><label class="form-field"><span>Invitation link</span><input class="form-control" type="url" readonly value="${esc(result.invitation_url)}"></label><p class="form-help">Select the link and copy it securely to send it to the employee.</p>`,
        "FINANCE & AUDIT PORTAL",
      );
      return;
    }
    toast(result.message);
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if (name === "finance-disbursement-ready") {
    const x=S.financeDisbursements.find((v)=>v.application_reference===id); if(!x)return;
    if(x.case){
      const c=x.case;
      const details=facts([["Application",x.application_reference],["Customer",x.customer],["Branch",x.branch],["Approved amount",money(x.approved_amount)],["Finance status",c.status.replaceAll("_"," ")],["Branch approval reference",c.approval_reference||"Not recorded"]]);
      if(c.status==="approved"||c.status==="processing"){
        const centralAccounts = await api("finance/demo-central-accounts/");
        S.financeDemoCentralAccounts = centralAccounts.results || [];
        await openDemoDisbursement(c.id);
        return;
      }
      const message=c.status==="ready_for_branch"||c.status==="awaiting_head_office"
        ?"Finance verification is complete. Waiting for the required Branch Manager approval."
        :"This case has already been sent for Branch Manager review.";
      modal("Finance disbursement",details+note(message,"shield-check"),"FINANCE STATUS",true);return;
    }
    const keys=["sanction_verified","rate_emi_verified","charges_verified","down_payment_confirmed","documents_verified","beneficiary_verified"];
    modal("Finance verification",facts([["Application",x.application_reference],["Customer",x.customer],["Branch",x.branch],["Approved amount",money(x.approved_amount)]])+form("finance-disbursement",keys.map((k)=>check(k,k.replaceAll("_"," "),false,true)).join("")+field("Verified provider beneficiary reference",inp("beneficiary_reference","","text",'required minlength="3" maxlength="80"'))+field("Remarks",textarea("remarks","",5,3)),"Ready for Branch Manager","",attr(id)),"FINANCE PREPARATION",true);return;
  }
  if (name === "demo-disbursement-process") {
    demoPaymentRetryId = "";
    await openDemoDisbursement(id);
    return;
  }
  if (name === "demo-central-account-edit") {
    openDemoCentralAccount(id);
    return;
  }
  if (name === "demo-central-account-new") {
    openDemoCentralAccount();
    return;
  }
  if (name === "demo-disbursement-change-beneficiary") {
    await openDemoDisbursement(id, true);
    return;
  }
  if (name === "demo-beneficiary-verify") {
    const result = await api(
      "finance/demo-beneficiaries/" + encodeURIComponent(id) + "/verify/",
      "POST",
      {},
    );
    toast(result.message);
    await openDemoDisbursement(result.beneficiary.case_id);
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if (name === "demo-disbursement-confirm") {
    await openDemoPaymentConfirm(id, demoPaymentRetryId);
    return;
  }
  if (name === "demo-payment-retry") {
    const result = await api("finance/demo-payments/" + encodeURIComponent(id) + "/");
    demoPaymentRetryId = id;
    await openDemoDisbursement(result.payment.case_id);
    return;
  }
  if (name === "demo-payment-refresh") {
    const result = await api(
      "finance/demo-payments/" + encodeURIComponent(id) + "/refresh/",
      "POST",
      {},
    );
    showDemoPaymentResult(result.payment);
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if (name === "demo-payment-approve") {
    const result = await api(
      "finance/demo-payments/" + encodeURIComponent(id) + "/approve/",
      "POST",
      { remarks: "Authorized by a different Finance Manager in the demo workflow." },
    );
    showDemoPaymentResult(result.payment);
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if (name === "demo-payment-receipt") {
    await download(
      "finance/demo-payments/" + encodeURIComponent(id) + "/receipt/",
      "DEMO-payment-receipt-" + id + ".pdf",
    );
    return;
  }
  if (name === "demo-payment-print") {
    const printWindow = window.open("about:blank", "_blank");
    if (!printWindow) throw new Error("Allow pop-ups to print the demo receipt.");
    try {
      const blob = await api(
        "finance/demo-payments/" + encodeURIComponent(id) + "/receipt/",
        "GET",
        null,
        { blob: true },
      );
      const url = URL.createObjectURL(blob);
      printWindow.location.href = url;
      window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (error) {
      printWindow.close();
      throw error;
    }
    return;
  }
  if (name === "demo-payment-view") {
    const result = await api("finance/demo-payments/" + encodeURIComponent(id) + "/");
    const payment = result.payment;
    modal(
      "Demo disbursement details",
      facts([
        ["Application", payment.application_reference],
        ["Customer", payment.customer_name],
        ["Dealer", payment.dealer_name],
        ["Payment amount", money(payment.payment_amount)],
        ["Status", payment.status.toUpperCase() + " · DEMO"],
        ["Transaction reference", payment.transaction_reference],
        ["Processed by", payment.processed_by_name],
        ["Payment date", fmtDate(payment.payment_date, true)],
        ["Payment rail", payment.payment_mode],
        ["Charges", money(payment.transaction_charges)],
        ["Simulated UTR", payment.simulated_utr_reference || "—"],
      ]) +
        note("Simulated payment only. No funds were transferred.", "shield-check"),
      "DEMO HISTORY",
      true,
    );
    return;
  }
  if(name==="disbursement-case"){
    const x=await api("branch/disbursements/cases/"+encodeURIComponent(id)+"/"),a=x.application||{},v=a.vehicle||{};
    const keys=["credit_approval","finance_verification","sanction_amount","kyc_verified","documents_executed","contribution_confirmed","vehicle_dealer_verified","dealer_bank_verified","insurance_vehicle_docs","conditions_clear","beneficiary_amount_match"];
    let controls="";
    if(["ready_for_branch","awaiting_head_office","on_hold"].includes(x.status)) controls=form("branch-disbursement-approve",field("Confirmed amount",inp("amount",x.approved_amount,"number",'required min="0.01" step="0.01"'))+keys.map(k=>check(k,k.replaceAll("_"," "),false,true)).join("")+field("Remarks",textarea("remarks","",4,3)),"Approve disbursement","",attr(id))+actBtn("disbursement-reject","Reject","circle-x",id)+actBtn("disbursement-hold","Put on hold","pause",id);
    else if(x.status==="approved"||x.status==="processing") controls=note("Approval reference "+x.approval_reference+". Finance Manager executes payment; no loan account is activated until a payment provider confirms success.","shield-check");
    const txSummary=(x.transactions||[]).map(t=>t.status+(t.is_sandbox?" (SANDBOX)":"")+(t.provider_reference?" / "+t.provider_reference:"")).join("; ")||"No provider transactions";
    modal("Disbursement "+x.application_reference,facts([["Provider transactions",txSummary],["Customer",a.customer||x.owner],["Customer ID",a.customer_id||x.owner_id],["Mobile / email",[a.mobile,a.email].filter(Boolean).join(" / ")||"Not recorded"],["Address",a.address||"Not recorded"],["KYC / PAN / Aadhaar",[a.kyc_status,a.pan_status,a.aadhaar_status].join(" / ")],["Vehicle",[v.manufacturer,v.model,v.variant].filter(Boolean).join(" ")],["On-road price",money(v.on_road_price)],["Dealer",v.dealer||"Not assigned"],["Dealer verified",v.dealer_status||"Not recorded"],["Dealer bank verified",v.dealer_bank_verified?"Yes":"No"],["Requested / approved",money(a.requested_amount)+" / "+money(x.approved_amount)],["Down payment",money(a.down_payment)],["Rate / term",(a.interest_rate||"-")+" / "+(a.tenure_months||"-")+" months"],["Finance Manager verification",x.finance_verified_at?(x.finance_verified_by_name||x.finance_verified_by)+" / "+fmtDate(x.finance_verified_at,true):"No"],["Finance remarks",x.finance_remarks||"-"],["Final amount",money(x.final_disbursement_amount)]])+controls+heading("Approval history")+history(x.history||[]),"BRANCH DISBURSEMENT",true);return;
  }
  if(name==="disbursement-reject"||name==="disbursement-hold"){const op=name.endsWith("reject")?"reject":"hold";modal(op==="reject"?"Reject disbursement":"Hold disbursement",form("branch-disbursement-"+op,field("Reason",textarea("remarks","",5,4)),op==="reject"?"Reject":"Place on hold","",attr(id)),"BRANCH DISBURSEMENT");return;}
  if(name==="dealer-bank-details-edit"){
    await openDealerDisbursement(id, true);
    return;
  }
  if(name==="dealer-bank-details-verify"){
    await openDemoDisbursement(id);
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if(name==="dealer-disbursement-confirm"){
    await openDemoDisbursement(id);
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if(name==="finance-disbursement-execute"){
    try{
      const result=await api("finance/disbursements/"+encodeURIComponent(id)+"/execute/","POST",{});
      toast(result.status==="disbursed"?"Payment confirmed and loan account activated.":result.status==="processing"?"Transfer is still processing.":"Disbursement request recorded.");
      closeModal();window.dispatchEvent(new Event("lendora:update"));
    }catch(e){toast(e.message,true);}
    return;
  }
  if (name.startsWith("auth-")) {
    authEmail = name === "auth-otp" && !d?.demo ? d?.me.email || "" : "";
    return showAuth(name.slice(5));
  }
  if (name === "pan-contact-support") {
    modal(
      "Contact Customer Support",
      `<p class="modal-intro">Please contact your POTLA Customer Support Executive and provide reference <strong>${esc(panDuplicateCustomerId)}</strong>. They can raise a review request after verifying your identity. A review does not permit creating a second account with the same PAN.</p>`,
      "DUPLICATE CUSTOMER REVIEW",
    );
    return;
  }
  if (name === "close") {
    closeModal();
    return;
  }
  if (name === "login-after-key") {
    closeModal();
    recovery = "";
    if (recoveryLogin) showAuth("login");
    else navigate("Dashboard");
    return;
  }
  if (name === "demo") {
    try {
      await api("auth/demo/", "POST", {});
      closeModal();
      navigate(
        S.portalContext === "finance_audit"
          ? "Finance & Audit Dashboard"
          : "Dashboard",
      );
    } catch (error) {
      toast(error.message || "The demo workspace could not be opened.", true);
    }
    return;
  }
  if (name === "project") {
    modal(
      "Project resources",
      `<div class="project-cover">${pillIcon("layers-3", "blue", 25)}<small class="eyebrow">UNIFIED LENDING SUITE</small><h3>Loan origination & management</h3><p>A standalone Python application, from customer onboarding to final repayment.</p></div><div class="stack-tags">${["Python", "Django", "DRF", "JWT", "Bootstrap 5", "Vanilla JavaScript"].map((t) => `<span>${t}</span>`).join("")}</div>` +
        facts([
          ["Interface", "Django templates · HTML, CSS, JavaScript"],
          ["Database", "PostgreSQL / local SQLite"],
          ["Included", "Migrations, tests, setup guide, local assets"],
          ["Frontend build", "Not required"],
        ]) +
        `<a class="action-btn btn-navy w-100" href="/download-project/" download="potla-los-lms.zip">${ic("download", 15)}Download Potla source ZIP</a>`,
      "PROJECT RESOURCES",
    );
    return;
  }
  if (name === "policy-desk") {
    modal(
      "Credit policy & pricing",
      policyBody() +
        actBtn("proposal", "Propose a change", "plus", "", "btn-navy"),
      "POLICY GOVERNANCE",
      true,
    );
    return;
  }
  if (name === "new-role") {
    roleForm();
    return;
  }
  if (name === "sms-start") {
    await api("me/mobile/start/", "POST", {});
    modal(
      "Verify mobile number",
      form(
        "sms-check",
        field(
          "SMS verification code",
          inp(
            "code",
            "",
            "text",
            'required pattern="[0-9]{4,10}" inputmode="numeric"',
          ),
        ),
        "Verify mobile",
      ),
      "MOBILE VERIFICATION",
    );
    return;
  }
  if (name === "workspaces") {
    if (!d.demo) {
      modal(
        "Your workspace",
        facts([
          ["Institution role", d.role],
          ["Branch", d.me.branch],
          ["Access", "Assigned by your administrator"],
        ]) +
          note(
            "Workspace switching is available only in the private demonstration.",
          ),
      );
      return;
    }
    const descriptions = [
      "Apply for loans, submit documents, and repay EMIs.",
      "Verify documents and recommend applications.",
      "Evaluate risk, make decisions, and issue sanctions.",
      "Manage the unified lending institution.",
      "Post transfers, collect EMIs, and reconcile receipts.",
    ];
    modal(
      "Choose a workspace",
      `<p class="modal-intro">Explore the same private sample institution from each role.</p><div class="role-list">${(d.workspaceRoles || ROLES).map((r, i) => `<button data-act="switch" data-id="${r}">${pillIcon(["user-round", "briefcase-business", "shield-check", "building-2", "wallet"][i] || "building-2", ["blue", "mint", "lavender", "amber", "blue"][i] || "blue")}<span><strong>${r} portal</strong><small>${descriptions[i] || { "Super Administrator": "Institution-wide policy and access governance.", "System Administrator": "Manage people, branches, products, and settings.", "Branch Manager": "Read your branch’s lending portfolio and reports.", "Customer Support Executive": "Manage customer queries and support conversations." }[r] || "Custom, permission-limited lending workspace."}</small></span>${(d.displayRole || d.role) === r ? ic("check", 17) : ic("chevron-right", 15)}</button>`).join("")}</div>`,
      "WORKSPACE SWITCHER",
    );
    return;
  }
  if (name === "switch") {
    if (id === "Branch Manager") {
      modal(
        "Choose Branch Manager branch",
        `<div class="role-list">${["Hyderabad", "Guntur", "Bangalore"].map((branch) => `<button data-act="switch-bm" data-id="${esc(branch)}"><span><strong>${esc(branch)}</strong><small>Open this branch's disbursement approval queue</small></span>${ic("chevron-right", 15)}</button>`).join("")}</div>`,
        "BRANCH WORKSPACE",
      );
      return;
    }
    await api("workspace/role/", "POST", { role: id });
    S.accessEvents = null;
    S.activeReport = id === "Finance Manager" ? "collections" : "applications";
    closeModal();
    navigate("Dashboard");
    toast("Switched to " + id.toLowerCase() + " workspace.");
    return;
  }
  if (name === "switch-bm") {
    await api("workspace/role/", "POST", {
      role: "Branch Manager",
      branch: id,
    });
    S.accessEvents = null;
    S.activeReport = "applications";
    closeModal();
    navigate("Dashboard");
    toast("Switched to Branch Manager - " + id + ".");
    return;
  }
  if (name === "account") {
    modal(
      "Account & workspace",
      `<div class="account-caption"><b class="big-initials account-photo">${S.profilePictureUrl ? `<img src="${esc(S.profilePictureUrl)}" alt="">` : esc(initials(d.me.name))}</b><h3>${esc(d.me.name)}</h3><p>${esc(d.me.email)}</p>${badge(d.role, "blue")}</div><div class="account-actions">${navBtn("My profile", "Manage profile")}${d.demo ? actBtn("workspaces", "Switch demo workspace", "layers-3") : ""}${d.demo ? actBtn("auth-login", "Sign in to a private account", "log-in", "", "btn-navy") : actBtn("logout", "Sign out securely", "log-out")}</div>`,
      "ACCOUNT CENTER",
    );
    return;
  }
  if (name === "profile-picture-remove") {
    await api("profile-picture/", "DELETE");
    const refreshed = new Promise((resolve) => {
      window.dispatchEvent(
        new CustomEvent("lendora:profile-picture-updated", {
          detail: { resolve },
        }),
      );
    });
    if (!(await refreshed))
      throw new Error("Picture removed, but the profile could not be refreshed.");
    toast("Profile picture removed.");
    return;
  }
  if (name === "logout") {
    await api("auth/logout/", "POST", {});
    S.logoutRole = S.data?.role || "";
    S.access = "";
    S.data = null;
    window.dispatchEvent(new Event("lendora:signedout"));
    return;
  }
  if (name === "notifications") {
    navigate("Notifications");
    closeModal();
    return;
  }
  if (name === "read-notices") {
    await api("notifications/", "POST", {});
    toast("Notifications marked as read.");
    return;
  }
  if (name === "search") {
    modal(
      "Search workspace",
      `<label class="list-search modal-search">${ic("search", 18)}<input type="search" placeholder="Search pages, applicants, or loan references…" id="quick-search"></label><div id="search-results"></div>`,
      "QUICK FIND",
    );
    searchResults("");
    setTimeout(() => $("#quick-search")?.focus(), 180);
    return;
  }
  if (name === "apply") {
    await applyStart(id);
    return;
  }
  if (name === "application-restart") {
    closeModal();
    await applyStart();
    return;
  }
  if (name === "application-otp-resend") {
    const result = await api(
      `applications/verification/${encodeURIComponent(id)}/resend/`,
      "POST",
      {},
    );
    applicationOtpDialog(result);
    toast(result.message);
    return;
  }
  if (name === "application-change-email") {
    modal(
      "Change Email Address",
      form(
        "application-change-email",
        field("Registered email address", inp("email", S.data.me.email, "email", "required autocomplete=\"email\"")),
        "Send new verification code",
        "",
        `data-id="${esc(id)}"`,
      ),
      "SECURE LOAN APPLICATION",
    );
    return;
  }
  if (name.startsWith("branch-report-")) {
    const format = name.endsWith("-pdf") ? "pdf" : "xlsx";
    const reportParams = new URLSearchParams({ format_file: format });
    if (S.page === "Dashboard") {
      Object.entries(S.branchDashboardFilters || {}).forEach(([key, value]) => {
        if (value) reportParams.set(key, value);
      });
    }
    await download(
      `branch/reports/?${reportParams.toString()}`,
      `Varun-Motors-branch-report.${format}`,
    );
    toast(`Your ${format.toUpperCase()} branch report is ready.`);
    return;
  }
  if (name.startsWith("collection-report-")) {
    const parts = name.split("-");
    const format = parts.pop();
    const kind = parts[2] || "daily";
    await download(
      `collection/reports/${kind}/?format_file=${format}`,
      `Potla-collection-${kind}.${format}`,
    );
    toast(`Your ${format.toUpperCase()} collection report is ready.`);
    return;
  }
  if (name === "sales-prescreen") {
    const formEl = $('form[data-form="sales-convert"]');
    const result = $("#sales-screen-result");
    if (!formEl || !result) return;
    const values = new FormData(formEl);
    const screen = await api(
      "sales/leads/" + encodeURIComponent(id) + "/prescreen/",
      "POST",
      {
        product: values.get("product"),
        amount: values.get("amount"),
        tenure: values.get("tenure"),
        on_road_price: values.get("on_road_price"),
      },
    );
    result.innerHTML =
      `<div class="review-box">${badge(screen.assessment)}${facts([
        ["Estimated EMI", money(screen.estimated_emi)],
        ["DTI / FOIR", screen.foir_percent + "%"],
        ["Loan-to-value", screen.ltv_percent + "%"],
        ["Credit score", "Not assessed"],
      ])}${note(screen.message, "shield-check")}</div>`;
    icons();
    return;
  }
  if (name.startsWith("sales-report-")) {
    const parts = name.split("-");
    const format = parts.pop();
    const reportType = parts.slice(2).join("-");
    await download(
      `sales/reports/${reportType}/?format_file=${format}`,
      `Potla-sales-${reportType}.${format}`,
    );
    toast(`Your ${format.toUpperCase()} report is ready.`);
    return;
  }
  if (name === "sales-lead-new") {
    modal(
      "Register customer lead",
      form(
        "sales-lead",
        `<div class="form-columns">${field("Customer full name", inp("name", "", "text", 'required minlength="2" maxlength="120"'))}${field("Date of birth", inp("date_of_birth", "", "date"))}${field("Mobile number", inp("mobile", "", "tel", 'required minlength="10" maxlength="15"'))}${field("Email address", inp("email", "", "email"))}${field("PAN number", inp("pan_number", "", "text", 'maxlength="10" pattern="[A-Za-z]{5}[0-9]{4}[A-Za-z]{1}"'))}${field("Aadhaar last 4 digits", inp("aadhaar_last4", "", "text", 'maxlength="4" pattern="[0-9]{4}"'))}${field("Lead status", select("status", [["new", "New Lead"], ["contacted", "Contacted"], ["interested", "Interested"], ["follow_up", "Follow-up Required"], ["documents_pending", "Documents Pending"], ["not_interested", "Not Interested"]]))}${field("Employment type", select("employment_type", [["", "Choose"], ["Salaried", "Salaried"], ["Self-employed", "Self-employed"]]))}${field("Employer / business", inp("employer"))}${field("Monthly income (₹)", inp("monthly_income", "", "number", 'min="0"'))}${field("Employment duration (months)", inp("employment_duration_months", 0, "number", 'min="0"'))}${field("Existing monthly EMIs (₹)", inp("existing_obligations", 0, "number", 'min="0"'))}${field("Vehicle type", select("vehicle_type", [["new_car", "New Car"], ["used_car", "Used Car"], ["two_wheeler", "Two-Wheeler"], ["commercial_vehicle", "Commercial Vehicle"]]))}${field("Vehicle condition", select("vehicle_condition", [["new", "New"], ["used", "Used"]]))}${field("Manufacturer", inp("manufacturer"))}${field("Model", inp("vehicle_model"))}${field("Variant", inp("variant"))}${field("Vehicle registration (if used)", inp("vehicle_registration"))}${field("On-road price (₹)", inp("on_road_price", 0, "number", 'min="0"'))}${field("Dealer / showroom", select("dealer_id", [["", "Not selected"], ...S.salesDealers.map((dealer) => [dealer.id, dealer.name])]))}${field("Dealer name (if unregistered)", inp("dealer_name"))}${field("Requested loan (₹)", inp("requested_amount", 0, "number", 'min="0"'))}${field("Down payment (₹)", inp("down_payment", 0, "number", 'min="0"'))}${field("Tenure (months)", inp("requested_tenure_months", 60, "number", 'required min="1" max="360"'))}${field("Interest level", select("interest_level", [["", "Not assessed"], ["high", "High"], ["medium", "Medium"], ["low", "Low"]]))}${field("Follow-up date", inp("follow_up_at", "", "datetime-local"))}</div>${field("Residential address", textarea("address"))}${field("Initial notes", textarea("notes"))}${note("Only the last four Aadhaar digits are stored here. Collect the full identifier only through the institution-approved KYC process.", "shield-check")}`,
        "Save lead",
        "",
      ),
      "LEAD MANAGEMENT",
      true,
    );
    return;
  }
  if (name === "sales-lead-edit") {
    const lead = S.salesLeads.find((item) => String(item.id) === String(id));
    if (!lead) return;
    modal(
      "Update lead status",
      form(
        "sales-lead-update",
        field(
          "Lead status",
          select("status", [
            ["new", "New Lead"],
            ["contacted", "Contacted"],
            ["interested", "Interested"],
            ["follow_up", "Follow-up Required"],
            ["documents_pending", "Documents Pending"],
            ["application_created", "Application Created"],
            ["not_interested", "Not Interested"],
          ], lead.status),
        ) +
          field("Next follow-up", inp("follow_up_at", lead.follow_up_at ? lead.follow_up_at.slice(0, 16) : "", "datetime-local")) +
          field("Lead notes", textarea("notes", lead.notes)),
        "Save updates",
        "",
        attr(id),
      ),
      "LEAD MANAGEMENT",
    );
    return;
  }
  if (name === "sales-interaction") {
    const lead = S.salesLeads.find((item) => String(item.id) === String(id));
    if (!lead) return;
    modal(
      "Record customer interaction",
      `<p class="modal-intro">${esc(lead.name)} · ${esc(lead.mobile)}</p>` +
        form(
          "sales-interaction",
          field("Contact type", select("channel", [["call", "Phone call"], ["email", "Email"], ["meeting", "Customer meeting"], ["note", "Interaction note"]])) +
            field("Discussion notes", textarea("summary", "", 3)) +
            field("Schedule next follow-up", inp("follow_up_at", "", "datetime-local")),
          "Save interaction",
          "",
          attr(id),
        ) +
        `<div class="case-history">${(lead.interactions || []).map((item) => `<div><span>${ic("check", 10)}</span><section><strong>${esc(item.channel)}</strong><p>${esc(item.summary)}</p><small>${fmtDate(item.created_at, true)}</small></section></div>`).join("")}</div>`,
      "CUSTOMER COMMUNICATION",
    );
    return;
  }
  if (name === "sales-convert") {
    const lead = S.salesLeads.find((item) => String(item.id) === String(id));
    if (!lead) return;
    const products = S.salesDashboard?.products || [];
    modal(
      "Create and submit application",
      `<p class="modal-intro">This creates one shared loan application record and submits it to the Loan Officer portal for verification. Preliminary screening is not a credit decision.</p>` +
        facts([
          ["Customer", lead.name],
          ["Vehicle", [lead.manufacturer, lead.vehicle_model, lead.variant].filter(Boolean).join(" ") || lead.vehicle_type.replaceAll("_", " ")],
          ["Requested amount", money(lead.requested_amount)],
          ["Dealer", lead.dealer_name || "Not recorded"],
        ]) +
        form(
          "sales-convert",
          field("Vehicle on-road price (₹)", inp("on_road_price", lead.on_road_price, "number", 'required min="1" step="0.01"')) +
            field("Auto-loan product", select("product", products.map((product) => [product.id, product.name]), "", "required")) +
            field("Requested loan amount (₹)", inp("amount", lead.requested_amount, "number", 'required min="1"')) +
            field("Tenure (months)", inp("tenure", lead.requested_tenure_months, "number", 'required min="1" max="360"')) +
            field("Application purpose", textarea("purpose", `Auto loan · ${lead.vehicle_type.replaceAll("_", " ")}`, 0, 2)) +
            note("Sales Officers can collect and submit information, but cannot approve/reject, verify KYC, or authorize disbursement.", "shield-check"),
          "Submit to Loan Officer",
          "",
          attr(id),
        ) +
        actBtn("sales-prescreen", "Run preliminary eligibility", "calculator", id) +
        `<div id="sales-screen-result"></div>`,
      "LOS APPLICATION",
      true,
    );
    return;
  }
  if (name === "sales-dealer-new") {
    modal(
      "Register dealer or showroom",
      form(
        "sales-dealer",
        `<div class="form-columns">${field("Dealer / showroom name", inp("name", "", "text", 'required minlength="2"'))}${field("Contact person", inp("contact_name"))}${field("Contact phone", inp("contact_phone", "", "tel", 'maxlength="24"'))}${field("Contact email", inp("contact_email", "", "email"))}${field("Branch", inp("branch", S.data.me.branch || ""))}</div>${field("Address", textarea("address"))}${note("New dealers are created as pending verification. Sales cannot edit banking, commission, or verification settings.", "shield-check")}`,
        "Register dealer",
      ),
      "DEALER MANAGEMENT",
    );
    return;
  }
  if (name === "apply-back") {
    const f = $("form[data-form=application]");
    if (f) Object.assign(draft, Object.fromEntries(new FormData(f)));
    step = Math.max(0, step - 1);
    applyForm();
    return;
  }
  if (name === "loan" || name === "review") {
    loanDialog(id, name === "review" ? "Review desk" : "Overview");
    return;
  }
  if (name === "product") {
    product(id);
    return;
  }
  if (name === "product-edit") {
    productEdit(id);
    return;
  }
  if (name === "upload") {
    upload(id);
    return;
  }
  if (name === "reupload") {
    const x = byId("documents", id);
    if (x) upload(x.app, id);
    return;
  }
  if (name === "document") {
    documentDetail(id);
    return;
  }
  if (name === "file-download") {
    const x = byId("documents", id);
    await download(
      "documents/" + encodeURIComponent(id) + "/file/",
      x?.name || "document",
    );
    return;
  }
  if (name === "pay") {
    const a = byId("applications", id);
    if (a) payDialog(a);
    return;
  }
  if (name === "receipt") {
    receipt(id);
    return;
  }
  if (name === "schedule") {
    schedule(id);
    return;
  }
  if (name === "ticket-new" || name === "ticket") {
    ticket(id);
    return;
  }
  if (name === "user-edit") {
    userEdit(id);
    return;
  }
  if (name === "proposal") {
    propose(id);
    return;
  }
  if (name === "proposal-review") {
    proposalReview(id);
    return;
  }
  if (name === "accept") {
    const a = byId("applications", id);
    modal(
      "Accept sanctioned terms",
      chip(a) +
        facts([
          ["Approved amount", money(a.recommended || a.amount)],
          ["Annual rate", a.rate + "%"],
          ["Tenure", a.tenure + " months"],
          ["Monthly EMI", money(a.emi)],
        ]) +
        note(
          a.sanctionTerms ||
            "Monthly reducing-balance instalments, subject to the signed loan agreement.",
        ) +
        form(
          "accept",
          check(
            "accept",
            "I have reviewed the sanction letter and accept these terms.",
            false,
            true,
          ),
          "Accept sanction",
          "",
          attr(id),
        ) +
        actBtn("sanction-pdf", "Download letter", "download", id),
      "CUSTOMER ACCEPTANCE",
    );
    return;
  }
  if (name === "resubmit") {
    modal(
      "Resubmit application",
      form(
        "resubmit",
        field("Response to review remarks", textarea("note", "", 4, 3)),
        "Resubmit for review",
        "",
        attr(id),
      ),
      "APPLICATION " + id,
    );
    return;
  }
  if (name === "customer") {
    const p = byId("profiles", id);
    if (p)
      modal(
        p.name,
        facts([
          ["Email", p.email],
          ["Contact", p.mobile || "Not provided"],
          ["Branch", p.branch],
          ["Employment", p.employment + " · " + (p.employer || "Not provided")],
          ["Income", money(p.income)],
          ["Monthly obligations", money(p.obligations)],
          ["KYC", p.kyc],
          ["Credit score", p.creditScore || "Not recorded"],
        ]) +
          heading("Application history") +
          d.applications
            .filter((a) => a.owner === p.id)
            .map(
              (a) =>
                `<button class="doc-row" data-act="loan" ${attr(a.id)}>${pillIcon("files")}${cell(a.product, a.id + " · " + money(a.amount))}${badge(a.stage)}</button>`,
            )
            .join(""),
        "CUSTOMER PROFILE",
      );
    return;
  }
  if (name === "branch-new") {
    modal(
      "Create branch",
      form(
        "branch",
        field(
          "Branch name",
          inp("name", "", "text", 'required minlength="2"'),
        ) +
          field(
            "Branch code",
            inp(
              "code",
              "",
              "text",
              'required pattern="[A-Za-z0-9]+" maxlength="12"',
            ),
          ) +
          field("Department", inp("department", "Lending operations")),
        "Create branch",
      ),
      "INSTITUTION SETTINGS",
    );
    return;
  }
  if (
    [
      "disburse",
      "collect",
      "bank-receive",
      "follow-up",
      "bank-import",
      "bank-review",
    ].includes(name)
  ) {
    financeDialog(name, id);
    return;
  }
  if (name === "reminders" || name === "remind") {
    modal(
      "Send repayment reminders",
      form(
        name,
        note(
          "Send in-app reminders only to active accounts due within seven days or already overdue. Duplicate notices are suppressed. No charges or external messages will be sent.",
          "bell",
        ),
        "Confirm reminders",
        "",
        attr(id),
      ),
      "CUSTOMER COMMUNICATION",
    );
    return;
  }
  if (name === "finish-followup") {
    await api("finance/complete/", "POST", { id });
    toast("Follow-up completed.");
    return;
  }
  if (name === "csv-template") {
    const p = d.payments.find(
      (p) =>
        !d.finance.entries.some(
          (e) => e.receipt === p.id && e.status === "Matched",
        ),
    );
    const text =
      "bank_reference,receipt_id,amount,settled_on\r\n" +
      (d.demo && p
        ? `DEMO-IMPORT-${p.id},${p.id},${p.amount},${iso(p.date)}\r\n`
        : "");
    const u = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
    const a = document.createElement("a");
    a.href = u;
    a.download = "Potla-bank-template.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(u), 1500);
    return;
  }
  if (name === "customer-sanction-download") {
    await download(
      customerDocumentPath("sanction", id),
      `POTLA-Sanction-Letter-${id}.pdf`,
    );
    toast("Your sanction letter PDF is ready.");
    return;
  }
  if (name === "customer-schedule-download") {
    await download(
      customerDocumentPath("schedule", id),
      `POTLA-EMI-Schedule-${id}.pdf`,
    );
    toast("Your repayment schedule PDF is ready.");
    return;
  }
  if (name === "customer-document-print") {
    await printCustomerPdf(el?.dataset.documentKind || "", id);
    return;
  }
  const reports = {
    "receipt-pdf": ["receipt", "pdf"],
    "sanction-pdf": ["sanction", "pdf"],
    "schedule-pdf": ["schedule", "pdf"],
    "schedule-xlsx": ["schedule", "xlsx"],
    "export-apps": ["applications", "xlsx"],
    "export-collections": ["collections", "xlsx"],
    "statement-pdf": ["statement", "pdf"],
    "statement-excel": ["statement", "xlsx"],
    "audit-export": ["audit", "xlsx"],
    "report-xlsx": [S.activeReport, "xlsx"],
    "report-pdf": [S.activeReport, "pdf"],
  };
  if (reports[name]) {
    const [kind, fmt] = reports[name];
    await download(
      reportUrl(kind, id, fmt, S.reportFrom, S.reportTo, S.reportBranch),
      `Potla-${kind}${id ? "-" + id : ""}.${fmt}`,
    );
    toast("Your " + fmt.toUpperCase() + " download is ready.");
    return;
  }
  if (name === "customer-emi-confirm") {
    confirmCustomerEMI(el?.dataset.account || "", el?.dataset.installment || "");
    return;
  }
  if (name === "customer-emi-proceed") {
    closeModal();
    await startCustomerEMICheckout(
      el?.dataset.account || "",
      el?.dataset.installment || "",
    );
    return;
  }
  if (name === "customer-emi-receipt") {
    await download(
      `/api/payments/emi/receipt/${encodeURIComponent(id)}/`,
      `POTLA-EMI-Receipt-${encodeURIComponent(id)}.pdf`,
    );
    toast("Your EMI payment receipt is ready.");
    return;
  }
  if (name === "checkout") {
    const a = byId("applications", id);
    const order = await api("checkout/", "POST", {
      action: "order",
      loan: id,
      due: a.due,
    });
    await ensureRazorpayCheckout();
    let paymentHandled = false;
    let paymentFailed = false;
    const checkout = new window.Razorpay({
      key: order.key,
      order_id: order.order,
      amount: order.amount,
      currency: order.currency,
      name: "POTLA Finance Solutions",
      description: (d.demo ? "DEMO TEST · " : "") + "EMI Payment · " + id,
      prefill: {
        name: d.me.name,
        email: d.me.email,
        contact: d.me.mobile || "",
      },
      notes: { loan_account: id },
      retry: { enabled: true },
      theme: { color: "#1b3558" },
      handler: async (proof) => {
        paymentHandled = true;
        try {
          const r = await api("checkout/", "POST", {
            action: "verify",
            ...proof,
          });
          await reload();
          receipt(r.reference);
        } catch (e) {
          toast(e.message, true);
        }
      },
      modal: {
        ondismiss: () => {
          if (!paymentHandled && !paymentFailed)
            toast("Payment cancelled. Your EMI is unchanged; you can retry.");
        },
      },
    });
    checkout.on("payment.failed", (response) => {
      paymentFailed = true;
      const message = response?.error?.description;
      toast(
        message
          ? "Payment failed: " + message
          : "Payment failed. Your EMI is unchanged; you can retry.",
        true,
      );
    });
    checkout.open();
  }
}
export function searchResults(q) {
  const d = S.data,
    term = q.toLowerCase(),
    pages = [
      ...new Set([
        ...groups(d.role).flatMap((g) => g[1].map((x) => x[0])),
        "Support center",
        "My profile",
        "Loan products",
        "EMI calculator",
        "Statements",
        "Disbursements",
        "Loan Disbursement Payment",
        "Collections",
        "Reconciliation",
        "Audit log",
      ]),
    ].filter((p) => allowed(p) && p.toLowerCase().includes(term));
  const as = q
    ? d.applications
        .filter((a) =>
          (a.product + a.id + owner(a.owner)).toLowerCase().includes(term),
        )
        .slice(0, 7)
    : [];
  $("#search-results").innerHTML =
    `<div class="search-menu">${pages.length ? "<small>PAGES</small>" : ""}${pages.map((p) => `<button data-nav="${esc(p)}">${ic("panel-top", 15)}<span>${esc(p)}</span>${ic("chevron-right", 13)}</button>`).join("")}${as.length ? "<small>LOAN APPLICATIONS</small>" : ""}${as.map((a) => `<button data-act="loan" ${attr(a.id)}>${ic("files", 15)}${cell(a.product, a.id + " · " + owner(a.owner))}${ic("chevron-right", 13)}</button>`).join("")}${!pages.length && !as.length ? empty("No matches found") : ""}</div>`;
  icons();
}
let demoPaymentRetryId = "";
function demoIdempotencyKey() {
  if (window.crypto?.randomUUID) return window.crypto.randomUUID();
  const bytes = new Uint8Array(16);
  window.crypto.getRandomValues(bytes);
  return Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
}
async function openDealerDisbursement(caseId, edit = false) {
  await openDemoDisbursement(caseId, edit);
  return;
  /*
  const item = await api("finance/dealer-disbursements/" + encodeURIComponent(caseId) + "/");
  const dealer = item.dealer || {};
  const payment = item.payment || {};
  const bank = item.bank;
  const payoutModeNote =
    item.payment_mode === "DEMO"
      ? note("DEMO MODE: no dealer bank transfer is made.", "flask-conical", "warm")
      : item.payment_mode === "NOT_CONFIGURED"
        ? note("RazorpayX Payouts are not configured for this private workspace. Standard Checkout keys cannot transfer money to a dealer.", "triangle-alert", "warm")
        : item.payment_mode === "RAZORPAYX_TEST"
          ? note("RAZORPAYX TEST MODE: provider test requests only; no live bank transfer.", "flask-conical", "warm")
          : note("RAZORPAYX LIVE MODE: confirming submits a real payout to the dealer.", "shield-check");
  if (edit || !bank || item.disbursement?.payment_status !== "PENDING_APPROVAL") {
    modal(
      "Dealer bank account details",
      payoutModeNote +
        form(
          "dealer-bank-details",
          `<h3 class="form-section-title">DEALER INFORMATION</h3><div class="form-grid">
            ${field("Dealer Name", inp("dealer_name", dealer.name === "Dealer not assigned" ? "" : dealer.name || "", "text", 'required maxlength="160"'))}
            ${field("Dealer ID", inp("dealer_id", dealer.dealer_id || "", "text", 'maxlength="60"'))}
            ${field("Contact Person", inp("contact_person", dealer.contact_person || "", "text", 'maxlength="120"'))}
            ${field("Mobile", inp("mobile", dealer.mobile || "", "tel", 'maxlength="24"'))}
            ${field("Email", inp("email", dealer.email || "", "email", 'maxlength="254"'))}
            ${field("Dealer Address", inp("address", dealer.address || "", "text", 'maxlength="500"'))}
            ${field("GSTIN", inp("gstin", dealer.gstin || "", "text", 'maxlength="15"'))}
          </div>
          <h3 class="form-section-title">CUSTOMER & VEHICLE INFORMATION</h3><div class="form-grid">
            ${field("Customer Name", inp("customer_name", payment.customer_name || "", "text", 'maxlength="160"'))}
            ${field("Loan Application ID", inp("loan_application_id", payment.loan_application_id || "", "text", 'maxlength="80"'))}
            ${field("Vehicle Make", inp("vehicle_make", payment.vehicle_make || "", "text", 'maxlength="100"'))}
            ${field("Vehicle Model", inp("vehicle_model", payment.vehicle_model || "", "text", 'maxlength="160"'))}
            ${field("Vehicle Registration Number", inp("vehicle_registration", payment.vehicle_registration || "", "text", 'maxlength="32"'))}
          </div>
          <h3 class="form-section-title">PAYMENT SUMMARY</h3><div class="form-grid">
            ${field("Approved Loan Amount (display override)", inp("approved_loan_amount", payment.approved_loan_amount || "0", "number", 'min="0" step="0.01"'))}
            ${field("Customer Down Payment", inp("customer_down_payment", payment.customer_down_payment || "0", "number", 'min="0" step="0.01"'))}
            ${field("Processing Fee", inp("processing_fee", payment.processing_fee || "0", "number", 'min="0" step="0.01"'))}
            ${field("Other Charges", inp("other_charges", payment.other_charges || "0", "number", 'min="0" step="0.01"'))}
            ${field("Final Disbursement Amount (display override)", inp("final_disbursement_amount", payment.final_disbursement_amount || "0", "number", 'min="0" step="0.01"'))}
          </div>
          <h3 class="form-section-title">BANK ACCOUNT INFORMATION</h3><div class="form-grid">
            ${field("Account Holder Name", inp("account_holder_name", bank?.account_holder_name || "", "text", 'required maxlength="160"'))}
            ${field("Bank Name", inp("bank_name", bank?.bank_name || "", "text", 'required maxlength="120"'))}
            ${field("Branch Name", inp("branch_name", bank?.branch_name || "", "text", 'required maxlength="120"'))}
            ${field("Account Number", inp("account_number", "", "password", 'required minlength="6" maxlength="34" autocomplete="off"'))}
            ${field("Confirm Account Number", inp("confirm_account_number", "", "password", 'required minlength="6" maxlength="34" autocomplete="off"'))}
            ${field("IFSC Code", inp("ifsc_code", bank?.ifsc_code || "", "text", 'required minlength="11" maxlength="11" pattern="[A-Za-z]{4}0[A-Za-z0-9]{6}"') )}
            ${field("Account Type", select("account_type", [["current", "Current"], ["savings", "Savings"]], bank?.account_type || "current"))}
            ${field("Bank Branch Address", inp("bank_branch_address", bank?.bank_branch_address || "", "text", 'required maxlength="500"'))}
          </div>
          <h3 class="form-section-title">BANK ACCOUNT PROOF</h3>
          ${field("Cancelled Cheque / Passbook / Account Proof (PDF, JPG or PNG)", `<input class="form-control" type="file" name="bank_proof" accept=".pdf,.jpg,.jpeg,.png" required>`)}
          <h3 class="form-section-title">PAYMENT INFORMATION</h3><div class="form-grid">
            ${field("Dealer Invoice Number", inp("dealer_invoice_number", payment.dealer_invoice_number || "", "text", 'required maxlength="80"'))}
            ${field("Dealer Invoice Amount", inp("dealer_invoice_amount", payment.dealer_invoice_amount || payment.approved_disbursement_limit || "", "number", `required min="0.01" max="${esc(payment.approved_disbursement_limit || "0")}" step="0.01"`))}
            ${field("Payment Remarks", textarea("payment_remarks", payment.payment_remarks || "", 4, 3))}
            ${field("Disbursement Reference", inp("disbursement_reference", payment.disbursement_reference || "", "text", 'maxlength="100"'))}
          </div>
          ${note("Format validation does not confirm account ownership or account existence.", "info")}
          ${note("Loan/customer details are editable disbursement snapshots and will not change the official loan record. The payout amount remains capped at the approved disbursement limit.", "shield-check")}`,
          "Save & Review",
          "",
          attr(caseId),
        ),
      "DEALER BANK ACCOUNT",
      true,
    );
    return;
  }
  if (bank.verification_status !== "verified") {
    modal(
      "Review dealer bank proof",
      facts([
        ["Dealer Name", dealer.name],
        ["Bank Name", bank.bank_name],
        ["Account Holder Name", bank.account_holder_name],
        ["Masked Account Number", bank.masked_account_number],
        ["IFSC Code", bank.ifsc_code],
        ["Verification Status", "Pending Finance Manager review"],
      ]) +
        note("Review the uploaded bank proof against the entered details before continuing. Format validation does not confirm account ownership.", "triangle-alert", "warm") +
        payoutModeNote +
        actBtn("dealer-bank-details-edit", "Edit Bank Details", "pencil", caseId) +
        actBtn("dealer-bank-details-verify", "I reviewed the bank proof", "shield-check", caseId, "btn-navy"),
      "BANK PROOF REVIEW",
      true,
    );
    return;
  }
  modal(
    "Dealer disbursement confirmation",
    facts([
      ["Dealer Name", dealer.name],
      ["Bank Name", bank.bank_name],
      ["Account Holder Name", bank.account_holder_name],
      ["Masked Account Number", bank.masked_account_number],
      ["IFSC Code", bank.ifsc_code],
      ["Loan Application ID", payment.loan_application_id],
      ["Dealer Invoice Number", payment.dealer_invoice_number],
      ["Approved Loan Amount", money(payment.approved_loan_amount)],
      ["Dealer Invoice / Payout Amount", money(payment.dealer_invoice_amount)],
      ["Approved Payout Limit", money(payment.approved_disbursement_limit)],
    ]) +
      payoutModeNote +
      actBtn("dealer-bank-details-edit", "Edit Bank Details", "pencil", caseId) +
      actBtn("dealer-disbursement-confirm", "Confirm & Release Payment", "landmark", caseId, "btn-navy"),
    "PAYMENT CONFIRMATION",
    true,
  );
  */
}
async function openDemoDisbursement(caseId, changeBeneficiary = false) {
  const item = await api(
    "finance/demo-disbursements/" + encodeURIComponent(caseId) + "/",
  );
  if (!S.financeDemoCentralAccounts?.some((account) => account.is_active)) {
    const centralAccounts = await api("finance/demo-central-accounts/");
    S.financeDemoCentralAccounts = centralAccounts.results || [];
  }
  const beneficiary = item.beneficiary;
  if (
    !changeBeneficiary &&
    beneficiary?.verification_status === "demo_verified" &&
    item.case_status !== "demo_processing"
  ) {
    await openDemoPaymentConfirm(caseId);
    return;
  }
  const dealerFacts = facts([
    ["Application", item.application_reference],
    ["Customer", item.customer_name + " · " + item.customer_id],
    ["Customer mobile", item.mobile || "Not recorded"],
    ["Dealer", item.dealer_name],
    ["Dealer ID", item.dealer_id || "Not recorded"],
    ["Contact person", item.dealer_contact_person || "Not recorded"],
    ["Dealer mobile", item.dealer_mobile || "Not recorded"],
    ["GSTIN", item.dealer_gstin || "Not recorded in LOS"],
    ["Dealer address", item.dealer_address || "Not recorded"],
    ["Vehicle", item.vehicle_model || "Not recorded"],
    ["On-road price", money(item.vehicle_on_road_price)],
    ["Approved / sanctioned", money(item.final_sanctioned_amount)],
    ["Customer down payment", money(item.customer_down_payment)],
    ["Processing fee", money(item.processing_fee)],
    ["Other charges", item.other_charges],
    ["Rate / tenure", item.interest_rate + "% / " + item.tenure_months + " months"],
    ["Remaining approved amount", money(item.remaining_amount)],
    ["Payment purpose", "Auto Loan Disbursement"],
  ]);
  const editableDetails =
    `<h3 class="form-section-title">EDITABLE DEMO DISBURSEMENT DETAILS</h3><div class="form-grid">` +
    field("Application Reference", inp("snapshot_application_reference", item.application_reference, "text", 'maxlength="80"')) +
    field("Customer Name", inp("snapshot_customer_name", item.customer_name, "text", 'maxlength="160"')) +
    field("Customer ID", inp("snapshot_customer_id", item.customer_id, "text", 'maxlength="80"')) +
    field("Customer Mobile", inp("snapshot_mobile", item.mobile, "tel", 'maxlength="24"')) +
    field("Dealer Name", inp("snapshot_dealer_name", item.dealer_name, "text", 'maxlength="160"')) +
    field("Dealer ID", inp("snapshot_dealer_id", item.dealer_id, "text", 'maxlength="60"')) +
    field("Dealer Contact Person", inp("snapshot_dealer_contact_person", item.dealer_contact_person, "text", 'maxlength="120"')) +
    field("Dealer Mobile", inp("snapshot_dealer_mobile", item.dealer_mobile, "tel", 'maxlength="24"')) +
    field("Dealer GSTIN", inp("snapshot_dealer_gstin", item.dealer_gstin, "text", 'maxlength="20"')) +
    field("Dealer Address", inp("snapshot_dealer_address", item.dealer_address, "text", 'maxlength="500"')) +
    field("Vehicle Details", inp("snapshot_vehicle_model", item.vehicle_model, "text", 'maxlength="200"')) +
    field("On-road Price (INR)", inp("snapshot_vehicle_on_road_price", item.vehicle_on_road_price, "number", 'min="0" step="0.01"')) +
    field("Approved / Sanctioned (INR)", inp("snapshot_final_sanctioned_amount", item.final_sanctioned_amount, "number", `required min="${esc(item.total_demo_paid || "0")}" max="${esc(item.approved_amount)}" step="0.01"`)) +
    field("Customer Down Payment (INR)", inp("snapshot_customer_down_payment", item.customer_down_payment, "number", 'min="0" step="0.01"')) +
    field("Processing Fee (INR)", inp("snapshot_processing_fee", item.processing_fee, "number", 'min="0" step="0.01"')) +
    field("Processing Fee Percent", inp("snapshot_processing_fee_percent", item.processing_fee_percent, "number", 'min="0" max="100" step="0.01"')) +
    field("Other Charges", inp("snapshot_other_charges", item.other_charges, "text", 'maxlength="300"')) +
    field("Interest Rate (%)", inp("snapshot_interest_rate", item.interest_rate, "number", 'min="0" max="100" step="0.001"')) +
    field("Tenure (months)", inp("snapshot_tenure_months", item.tenure_months, "number", 'required min="1" max="360" step="1"')) +
    field("Payment Purpose", inp("snapshot_payment_purpose", item.payment_purpose || "Auto Loan Disbursement", "text", 'maxlength="120"')) +
    `</div><p class="form-hint">These values are saved as editable payment snapshots only. The original loan and customer records are not changed, and the simulator cannot exceed the approved loan limit.</p>`;
  if (item.case_status === "demo_processing") {
    const active = (item.payments || []).find((payment) => payment.status === "pending");
    modal(
      "Demo payment processing",
      dealerFacts +
        note("The simulator has returned PENDING. No funds were transferred and the loan is not marked disbursed.", "clock-3", "warm") +
        (active
          ? actBtn("demo-payment-refresh", "Refresh demo status", "refresh-cw", active.id, "btn-navy")
          : ""),
      "DEMO / SANDBOX",
      true,
    );
    return;
  }
  if (changeBeneficiary || !beneficiary) {
    const sampleAccount = "SAMPLE000012345678";
    modal(
      "Dealer sample bank details",
      note(
          "DEMO ONLY: enter the visibly marked sample account below. Real account numbers and real bank details are rejected and never stored.",
          "shield-check",
        ) +
        form(
          "demo-beneficiary",
          editableDetails +
            `<h3 class="form-section-title">SAMPLE BENEFICIARY BANK DETAILS</h3><div class="form-grid">${field("Account Holder Name", inp("account_holder_name", beneficiary?.account_holder_name || "SAMPLE " + (item.dealer_name || "DEALER").toUpperCase(), "text", 'required minlength="7" maxlength="160"'))}${field("Bank Name", inp("bank_name", beneficiary?.bank_name || "SAMPLE DEMO BANK", "text", 'required minlength="7" maxlength="120"'))}${field("Bank Branch", inp("bank_branch", beneficiary?.bank_branch || "SAMPLE DIGITAL BRANCH", "text", 'required minlength="7" maxlength="120"'))}${field("Account Number", inp("account_number", sampleAccount, "text", 'required minlength="12" maxlength="30" pattern="SAMPLE[A-Za-z0-9]{6,24}" autocomplete="off"'))}${field("Confirm Account Number", inp("confirm_account_number", sampleAccount, "text", 'required minlength="12" maxlength="30" pattern="SAMPLE[A-Za-z0-9]{6,24}" autocomplete="off"'))}${field("IFSC Code", inp("ifsc_code", beneficiary?.ifsc_code || "DEMO0000001", "text", 'required minlength="11" maxlength="11" pattern="[A-Za-z]{4}0[A-Za-z0-9]{6}"'))}${field("Account Type", select("account_type", [["current", "Current"], ["savings", "Savings"]], beneficiary?.account_type || "current"))}${field("Beneficiary Reference", inp("beneficiary_reference", beneficiary?.beneficiary_reference || "SAMPLE-BEN-" + item.application_reference.replace(/[^A-Za-z0-9-]/g, ""), "text", 'required minlength="8" maxlength="80"'))}</div>`,
          "Save SAMPLE Bank Details",
          "",
          attr(caseId),
        ),
      "DEMO BENEFICIARY",
      true,
    );
    return;
  }
  const beneficiaryFacts = facts([
    ["Beneficiary", beneficiary.account_holder_name],
    ["Bank", beneficiary.bank_name],
    ["Branch", beneficiary.bank_branch],
    ["Account", beneficiary.masked_account_number],
    ["IFSC", beneficiary.ifsc_code],
    ["Verification", beneficiary.verification_status.replaceAll("_", " ")],
    ["Verified at", beneficiary.verified_at ? fmtDate(beneficiary.verified_at, true) : "Not verified"],
  ]);
  if (beneficiary.verification_status !== "demo_verified") {
    modal(
      "Verify sample beneficiary",
      dealerFacts +
        beneficiaryFacts +
        note("Verification is a local format check only. It does not confirm that an account exists or belongs to the dealer.", "info") +
        actBtn("demo-beneficiary-verify", "Verify Beneficiary · DEMO", "badge-check", beneficiary.id, "btn-navy") +
        actBtn("demo-disbursement-change-beneficiary", "Change sample details", "pencil", caseId),
      "DEMO BENEFICIARY",
      true,
    );
    return;
  }
  modal(
    "Beneficiary verified",
    dealerFacts +
      beneficiaryFacts +
      note("DEMO VERIFIED · simulated local validation only. No banking network was contacted.", "badge-check") +
      actBtn("demo-disbursement-confirm", "Review Demo Payment", "arrow-right", caseId, "btn-navy") +
      actBtn("demo-disbursement-change-beneficiary", "Change sample details", "pencil", caseId),
    "DEMO BENEFICIARY",
    true,
  );
}
function openDemoCentralAccount(accountId = "") {
  const account = (S.financeDemoCentralAccounts || []).find(
    (item) => String(item.id) === String(accountId),
  );
  const nextReference =
    "DEMO-HO-" + String((S.financeDemoCentralAccounts || []).length + 1).padStart(3, "0");
  const body =
    note(
      "Fictional demo values only. Account numbers are encrypted at rest and shown only as a mask. Do not enter real bank details.",
      "shield-check",
      "warm",
    ) +
    form(
      "demo-central-account",
      `<div class="form-grid">${field("DEMO Account Reference", inp("account_reference", account?.account_reference || nextReference, "text", 'required pattern="DEMO-[A-Za-z0-9-]{3,34}"'))}${field("Account Holder", inp("account_holder_name", account?.account_holder_name || "SAMPLE POTLA FINANCE SOLUTIONS", "text", 'required maxlength="160"'))}${field("Sample Bank", inp("bank_name", account?.bank_name || "SAMPLE DEMO BANK", "text", 'required maxlength="120"'))}${field("Sample Branch", inp("branch_name", account?.branch_name || "SAMPLE HEAD OFFICE", "text", 'required maxlength="120"'))}${field("Sample Account Number", inp("account_number", account ? "" : "SAMPLEPOTLA000002", "text", `${account ? "" : "required "}pattern="SAMPLE[A-Za-z0-9]{6,24}" maxlength="30" autocomplete="off"`))}${field("Demo IFSC", inp("ifsc_code", account?.ifsc_code || "DEMO0000001", "text", 'required minlength="11" maxlength="11" pattern="[A-Za-z]{4}0[A-Za-z0-9]{6}"'))}${field("Opening Demo Balance (INR)", inp("opening_demo_balance", account?.opening_demo_balance || "50000000.00", "number", 'required min="0" step="0.01"'))}${field("NEFT Charge (INR)", inp("neft_charge", account?.neft_charge || "25.00", "number", 'required min="0" step="0.01"'))}${field("RTGS Charge (INR)", inp("rtgs_charge", account?.rtgs_charge || "50.00", "number", 'required min="0" step="0.01"'))}${field("RTGS Minimum (INR)", inp("rtgs_minimum", account?.rtgs_minimum || "200000.00", "number", 'required min="0" step="0.01"'))}</div>${account ? `<p class="form-hint">Leave the account number empty to keep the current encrypted value. The opening balance is locked after ledger entries exist.</p>` : ""}${check("maker_checker_enabled", "Require a different Finance Manager to authorize payments", Boolean(account?.maker_checker_enabled))}${check("is_active", "Account is active for demo payments", account?.is_active !== false)}`,
      "Save Demo Account",
      "",
      attr(accountId),
    );
  modal(
    account ? "Configure demo central account" : "Add demo central account",
    body,
    "DEMO CENTRAL ACCOUNT",
    true,
  );
}
async function openDemoPaymentConfirm(caseId, retryPaymentId = "") {
  const item = await api(
    "finance/demo-disbursements/" + encodeURIComponent(caseId) + "/",
  );
  const centralAccounts = await api("finance/demo-central-accounts/");
  S.financeDemoCentralAccounts = centralAccounts.results || [];
  if (!item.beneficiary || item.beneficiary.verification_status !== "demo_verified") {
    await openDemoDisbursement(caseId);
    return;
  }
  const bene = item.beneficiary;
  const accounts = (S.financeDemoCentralAccounts || []).filter(
    (account) => account.is_active,
  );
  const defaultAccount = accounts[0];
  if (!defaultAccount) throw new Error("No active demo central account is configured.");
  const body =
    facts([
      ["Application Number", item.application_reference],
      ["Customer", item.customer_name],
      ["Dealer", item.dealer_name],
      ["Beneficiary", bene.account_holder_name],
      ["Bank", bene.bank_name],
      ["Masked Account", bene.masked_account_number],
      ["IFSC", bene.ifsc_code],
      ["Approved Loan Amount", money(item.final_sanctioned_amount)],
      ["Payment Amount Remaining", money(item.remaining_amount)],
      ["Payment Rail", "NEFT / RTGS · DEMO SIMULATED"],
      ["Payment Purpose", "Auto Loan Disbursement"],
      ["Payment Date", fmtDate(new Date().toISOString(), true)],
    ]) +
    note(
      "This action runs the configured demo simulator only. It cannot transfer funds or activate a production loan account. The selected rail charge is included in the demo account debit.",
      "shield-check",
    ) +
    actBtn(
      "demo-disbursement-change-beneficiary",
      "Edit Loan / Beneficiary Details",
      "pencil",
      caseId,
    ) +
    `<input type="hidden" name="idempotency_key" value="${esc(demoIdempotencyKey())}">` +
    `<div class="form-grid">${field("Source Head Office Account", select("source_account_id", accounts.map((account) => [account.id, `${account.account_reference} · ${account.masked_account_number} · available ${money(account.available_demo_balance)} · NEFT ${money(account.neft_charge)} · RTGS ${money(account.rtgs_charge)} / min ${money(account.rtgs_minimum)}`]), String(defaultAccount.id)))}${field("Payment Rail", select("payment_mode", [["NEFT", `NEFT · charge ${money(defaultAccount.neft_charge)}`], ["RTGS", `RTGS · charge ${money(defaultAccount.rtgs_charge)} · minimum ${money(defaultAccount.rtgs_minimum)}`]], "NEFT"))}${field("Disbursement Type", select("payment_type", [["full", "Full remaining amount"], ["partial", "Partial amount"]], "full"))}${field("Payment Amount", inp("amount", item.remaining_amount, "number", `required min="0.01" max="${esc(item.remaining_amount)}" step="0.01"`))}</div>` +
    check("confirmation", "I have verified the beneficiary and payment details. I understand this is a simulated payment.", false, true) +
    field("Finance Manager Remarks", textarea("remarks", "", 5, 3));
  const retryAttribute = retryPaymentId
    ? `data-retry-payment="${esc(retryPaymentId)}"`
    : "";
  modal(
    "Loan disbursement payment summary",
    `<h3 class="form-section-title">LOAN DISBURSEMENT PAYMENT SUMMARY</h3>${form(
      "demo-payment-confirm",
      body,
      "Confirm Demo Payment",
      "",
      `${attr(caseId)} ${retryAttribute}`,
    )}`,
    "DEMO / SANDBOX CONFIRMATION",
    true,
  );
}
function showDemoPaymentResult(payment) {
  const details = facts([
    ["Payment Status", payment.status === "successful" ? "SUCCESSFUL — DEMO" : payment.status.toUpperCase() + " — DEMO"],
    ["Transaction Reference", payment.transaction_reference],
    ["Application Number", payment.application_reference],
    ["Customer", payment.customer_name],
    ["Dealer", payment.dealer_name],
    ["Beneficiary", payment.beneficiary_name],
    ["Bank", payment.bank_name],
    ["Masked Account", payment.masked_account_number],
    ["IFSC", payment.ifsc_code],
    ["Disbursement Amount", money(payment.payment_amount)],
    ["Transaction Charges", money(payment.transaction_charges)],
    ["Total Demo Debit", money(payment.total_debit)],
    ["Payment Date", fmtDate(payment.payment_date, true)],
    ["Finance Manager", payment.processed_by_name],
    ["Payment Rail", payment.payment_mode + " · DEMO"],
    ["Simulated UTR", payment.simulated_utr_reference || "Pending simulator result"],
    ["Source Account", payment.source_account?.account_reference || "DEMO Head Office"],
    ["Retry attempt", payment.attempt_number],
  ]);
  if (payment.status === "successful") {
    modal(
      "DEMO PAYMENT SUCCESSFUL",
      `<div class="demo-payment-success">${ic("circle-check-big", 30)}<strong>SUCCESSFUL — DEMO</strong><span>No real funds were transferred.</span></div>` +
        details +
        actBtn("demo-payment-receipt", "Download Payment Advice / Receipt", "download", payment.id, "btn-navy") +
        actBtn("demo-payment-print", "Print Receipt", "printer", payment.id) +
        actBtn("demo-payment-view", "View Disbursement Details", "file-search", payment.id) +
        navBtn("Dashboard", "Return to Dashboard"),
      "DEMO PAYMENT SUCCESS",
      true,
    );
  } else if (payment.status === "failed") {
    modal(
      "DEMO PAYMENT FAILED",
      `<div class="demo-payment-failed">${ic("circle-x", 26)}<strong>FAILED — DEMO</strong></div>` +
        details +
        note(payment.failure_reason || "The demo simulator reported a failed payment.", "circle-alert", "warm") +
        actBtn("demo-payment-retry", "Retry Demo Payment", "rotate-ccw", payment.id, "btn-navy"),
      "DEMO PAYMENT FAILURE",
      true,
    );
  } else if (payment.status === "awaiting_approval") {
    modal(
      "Demo payment awaiting checker",
      `<div class="demo-payment-pending">${ic("user-check", 26)}<strong>AWAITING CHECKER — DEMO</strong></div>` +
        details +
        note("A different authorized Finance Manager must approve this payment. No ledger debit has been recorded.", "shield-check", "warm"),
      "MAKER-CHECKER APPROVAL",
      true,
    );
  } else {
    modal(
      "DEMO PAYMENT PENDING",
      `<div class="demo-payment-pending">${ic("clock-3", 26)}<strong>PENDING — DEMO</strong></div>` +
        details +
        note("The loan is not marked disbursed until the simulator returns a confirmed success.", "clock-3", "warm") +
        actBtn("demo-payment-refresh", "Refresh Demo Status", "refresh-cw", payment.id, "btn-navy"),
      "DEMO PAYMENT PROCESSING",
      true,
    );
  }
}
export async function submit(f) {
  const type = f.dataset.form,
    id = f.dataset.id || "",
    data = new FormData(f),
    b = Object.fromEntries(data),
    d = S.data;
  let r;
  if (type === "profile-picture") {
    const file = data.get("file");
    if (!(file instanceof File) || !file.size)
      throw new Error("Choose an image to upload.");
    const upload = new FormData();
    upload.append("file", file);
    r = await api("profile-picture/", "POST", upload);
    const refreshed = new Promise((resolve) => {
      window.dispatchEvent(
        new CustomEvent("lendora:profile-picture-updated", {
          detail: { resolve },
        }),
      );
    });
    if (!(await refreshed) || !S.profilePictureUrl)
      throw new Error(
        "Upload was saved, but the profile picture could not be loaded. Refresh and check your profile.",
      );
    toast(r.message || "Profile picture updated.");
    return;
  }
  if (type === "dealer-bank-details") {
    await openDemoDisbursement(id);
    toast("Use the DEMO sample beneficiary flow for NEFT / RTGS disbursement.");
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if (type === "demo-beneficiary") {
    await api(
      "finance/demo-disbursements/" + encodeURIComponent(id) + "/beneficiary/",
      "POST",
      {
        account_holder_name: b.account_holder_name,
        bank_name: b.bank_name,
        bank_branch: b.bank_branch,
        account_number: b.account_number,
        confirm_account_number: b.confirm_account_number,
        ifsc_code: b.ifsc_code,
        account_type: b.account_type,
        beneficiary_reference: b.beneficiary_reference,
        details: {
          application_reference: b.snapshot_application_reference,
          customer_name: b.snapshot_customer_name,
          customer_id: b.snapshot_customer_id,
          mobile: b.snapshot_mobile,
          dealer_name: b.snapshot_dealer_name,
          dealer_id: b.snapshot_dealer_id,
          dealer_contact_person: b.snapshot_dealer_contact_person,
          dealer_mobile: b.snapshot_dealer_mobile,
          dealer_gstin: b.snapshot_dealer_gstin,
          dealer_address: b.snapshot_dealer_address,
          vehicle_model: b.snapshot_vehicle_model,
          vehicle_on_road_price: b.snapshot_vehicle_on_road_price,
          final_sanctioned_amount: b.snapshot_final_sanctioned_amount,
          customer_down_payment: b.snapshot_customer_down_payment,
          processing_fee: b.snapshot_processing_fee,
          processing_fee_percent: b.snapshot_processing_fee_percent,
          other_charges: b.snapshot_other_charges,
          interest_rate: b.snapshot_interest_rate,
          tenure_months: b.snapshot_tenure_months,
          payment_purpose: b.snapshot_payment_purpose,
        },
      },
    );
    toast("Sample bank details saved. The full account number was not stored.");
    await openDemoDisbursement(id);
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if (type === "demo-central-account") {
    const account = {
      id: id || undefined,
      account_reference: b.account_reference,
      account_holder_name: b.account_holder_name,
      bank_name: b.bank_name,
      branch_name: b.branch_name,
      account_number: b.account_number || "",
      ifsc_code: b.ifsc_code,
      opening_demo_balance: b.opening_demo_balance,
      neft_charge: b.neft_charge,
      rtgs_charge: b.rtgs_charge,
      rtgs_minimum: b.rtgs_minimum,
      maker_checker_enabled: data.get("maker_checker_enabled") === "on",
      is_active: data.get("is_active") === "on",
    };
    await api("finance/demo-central-accounts/", "POST", account);
    S.financeDemoCentralAccounts =
      (await api("finance/demo-central-accounts/")).results || [];
    toast("Demo central account configuration saved.");
    closeModal();
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if (type === "demo-payment-confirm") {
    const retryId = f.dataset.retryPayment || "";
    const path = retryId
      ? "finance/demo-payments/" + encodeURIComponent(retryId) + "/retry/"
      : "finance/demo-disbursements/" + encodeURIComponent(id) + "/execute/";
    r = await api(path, "POST", {
      idempotency_key: b.idempotency_key,
      amount: b.amount,
      payment_type: b.payment_type,
      payment_mode: b.payment_mode,
      source_account_id: b.source_account_id,
      confirmation: data.get("confirmation") === "on",
      remarks: b.remarks || "",
    });
    demoPaymentRetryId = "";
    closeModal();
    showDemoPaymentResult(r.payment);
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if (type === "demo-payment-filters") {
    S.financeDemoFilters = {
      date_from: b.date_from || "",
      date_to: b.date_to || "",
      branch: b.branch || "",
      dealer: b.dealer || "",
      status: b.status || "",
    };
    const query = new URLSearchParams(
      Object.entries(S.financeDemoFilters).filter(([, value]) => value),
    );
    const result = await api("finance/demo-payments/?" + query.toString());
    S.financeDemoPayments = result.results || [];
    S.financeDemoMetrics = result.metrics || {};
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if(type==="finance-disbursement"){
    const keys=["sanction_verified","rate_emi_verified","charges_verified","down_payment_confirmed","documents_verified","beneficiary_verified"],checklist={};for(const k of keys)checklist[k]=data.get(k)==="on";
    r=await api("finance/disbursements/ready/","POST",{application_reference:id,checklist,remarks:b.remarks||"",beneficiary_reference:b.beneficiary_reference||""});toast(r.message||"Finance verification recorded.");closeModal();window.dispatchEvent(new Event("lendora:update"));return;
  }
  if(type==="branch-disbursement-approve"){
    const keys=["credit_approval","finance_verification","sanction_amount","kyc_verified","documents_executed","contribution_confirmed","vehicle_dealer_verified","dealer_bank_verified","insurance_vehicle_docs","conditions_clear","beneficiary_amount_match"],checklist={};for(const k of keys)checklist[k]=data.get(k)==="on";
    r=await api("branch/disbursements/cases/"+encodeURIComponent(id)+"/approve/","POST",{amount:b.amount,checklist,remarks:b.remarks||""});toast(r.message||"Approval recorded.");closeModal();window.dispatchEvent(new Event("lendora:update"));return;
  }
  if(type==="branch-disbursement-reject"||type==="branch-disbursement-hold"){
    const op=type.endsWith("reject")?"reject":"hold";r=await api("branch/disbursements/cases/"+encodeURIComponent(id)+"/"+op+"/","POST",{remarks:b.remarks||""});toast(r.message||"Case updated.");closeModal();window.dispatchEvent(new Event("lendora:update"));return;
  }
  if (type === "authentication") {
    if (authMode === "invite-accept") {
      r = await api("finance-audit/invitations/accept/", "POST", {
        token: b.invitation_token,
      });
      history.replaceState(null, "", "/finance-audit/login/");
      authEmail = r.email || "";
      showAuth("login", "finance_audit");
      toast(r.message || "Your Finance & Audit account is active.");
      return;
    }
    if (
      authMode === "login" &&
      authRole === "finance_audit" &&
      String(b.employee_id || "").trim().toLowerCase() ===
        String(b.email || "").trim().toLowerCase()
    ) {
      throw new Error(
        "Enter your assigned employee ID in the Employee ID field; do not repeat your email address.",
      );
    }
    if ((authMode === "register" || authMode === "reset") && b.confirm_password !== b.password) {
      throw new Error("Password and confirm password do not match.");
    }
    if (b.email) authEmail = b.email;
    if (authMode === "register" && authRole === "finance_audit") {
      r = await api("finance-audit/registrations/", "POST", {
        full_name: b.full_name,
        employee_id: b.employee_id,
        email: authEmail,
        mobile: b.mobile,
        department: b.department,
        designation: b.designation,
        branch: b.branch,
        reporting_manager: b.reporting_manager,
        password: b.password,
        confirm_password: b.confirm_password,
        terms_accepted: data.get("terms_accepted") === "on",
      });
      modal(
        "Registration pending approval",
        `<p class="modal-intro">${esc(r.message)}</p><p class="form-help">Save this recovery key securely. It can be used to reset your password after your account is approved.</p><code class="recovery-key">${esc(r.recovery_key)}</code>${actBtn("auth-login", "Return to sign in", "arrow-left", "", "btn-navy")}`,
        "FINANCE & AUDIT PORTAL",
      );
      return;
    }
    if (authMode === "register" && authRole === "customer") {
      pendingRegistration = {
        ...b,
        email: authEmail,
        role: "customer",
        pan: String(b.pan || "").replace(/\s+/g, "").toUpperCase(),
      };
      const check = await api("customers/check-pan-duplicate/", "POST", {
        pan_number: pendingRegistration.pan,
        email: pendingRegistration.email,
      });
      panChallenge = check.challenge;
      showAuth("pan-verify", "customer");
      return;
    }
    if (authMode === "pan-verify") {
      const result = await api("customers/verify-pan-duplicate/", "POST", {
        challenge: panChallenge,
        code: b.code,
      });
      if (result.exists) {
        panDuplicateCustomerId = result.duplicate_customer_id;
        pendingRegistration = null;
        modal(
          "Duplicate Customer Detected!",
          `<p class="modal-intro">This PAN number is already registered in the POTLA LOS &amp; LMS system. Please verify the details before proceeding.</p><dl class="fact-list"><div><dt>${result.can_login ? "Customer ID" : "Prospect Reference"}</dt><dd>${esc(result.duplicate_customer_id)}</dd></div><div><dt>Customer Name</dt><dd>${esc(result.masked_customer_name)}</dd></div><div><dt>Mobile</dt><dd>${esc(result.masked_mobile_number)}</dd></div><div><dt>Registration Date</dt><dd>${esc(result.registration_date)}</dd></div><div><dt>Status</dt><dd>${esc(result.customer_status)}</dd></div></dl><p class="form-help">For your protection, other customer details are not shown.</p><div class="auth-alternatives">${result.can_login ? actBtn("auth-login", "Existing Customer Login", "log-in", "", "btn-navy") : ""}${actBtn("pan-contact-support", "Contact Support", "life-buoy")}</div>`,
          "SECURE IDENTITY CHECK",
        );
        return;
      }
      authMode = "register";
      toast("PAN is available for registration.");
      r = await api("auth/register/", "POST", {
        ...pendingRegistration,
        pan_verification_token: result.registration_token,
      });
      pendingRegistration = null;
      panChallenge = "";
    } else {
      const path =
        authMode === "verify"
          ? "verify"
          : authMode === "register" && authRole !== "customer"
            ? "employee/register"
            : authMode;
      r = await api("auth/" + path + "/", "POST", {
        ...b,
        email: authEmail,
        challenge: authChallenge,
      });
    }
    if (r.challenge) {
      authChallenge = r.challenge;
      showAuth("verify");
      return;
    }
    if (r.recovery) {
      recovery = r.recovery;
      recoveryLogin = !!r.requiresSignIn || authMode === "reset";
      modal(
        "Save your recovery key",
        `<p class="modal-intro">Store this key in a secure password manager. It is shown only once and is required to reset your password without a signed-in session.</p><code class="recovery-key">${esc(recovery)}</code>` +
          actBtn(
            "login-after-key",
            "I saved my recovery key",
            "check",
            "",
            "btn-navy w-100",
          ),
        "ACCOUNT RECOVERY",
      );
      return;
    }
    if (r.data) {
      closeModal();
      navigate(authRole === "finance_audit" ? "Finance & Audit Dashboard" : "Dashboard");
      toast("You are signed in.");
    }
    return;
  }
  if (type === "finance-audit-filters") {
    S.financeAuditFilters = {
      date_from: b.date_from || "",
      date_to: b.date_to || "",
      branch: b.branch || "",
    };
    window.dispatchEvent(new Event("lendora:update"));
    return;
  }
  if (type === "application") {
    Object.assign(draft, b);
    if (step < 2) {
      step++;
      applyForm();
      return;
    }
    if (
      !d.demo &&
      (!applicationContactVerified("sms", draft.mobile) ||
        !applicationContactVerified("email", draft.email))
    ) {
      applyForm();
      throw new Error(
        "Mobile or email verification expired. Verify both contacts again before submitting.",
      );
    }
    if (d.demo) {
      r = await api("applications/", "POST", {
        ...draft,
        consent: data.has("consent"),
      });
      modal(
        "Demo application submitted",
        `<div class="payment-display success">${pillIcon("circle-check", "mint", 29)}<small>DEMO APPLICATION</small><h3 class="reference-result">${esc(r.reference)}</h3><p>This sample application is available for portal demonstration. Demo workspaces do not send email OTPs.</p></div><div class="button-row">${actBtn("upload", "Upload documents", "upload", r.reference, "btn-navy")}${actBtn("loan", "Track application", "arrow-right", r.reference)}</div>`,
        "DEMO LOAN ORIGINATION",
      );
      return;
    }
    r = await api("applications/submit/", "POST", {
      ...draft,
      submission_id: draft.submissionId,
      consent: data.has("consent"),
    });
    if (r.status === "submitted") {
      modal(
        "Application submitted",
        `<div class="payment-display success">${pillIcon("circle-check", "mint", 29)}<small>APPLICATION RECEIVED</small><h3 class="reference-result">${esc(r.application_reference)}</h3><p>Your mobile number and email have been verified. Your vehicle loan application has been submitted successfully.</p></div><div class="button-row">${actBtn("upload", "Upload documents", "upload", r.application_reference, "btn-navy")}${actBtn("loan", "Track application", "arrow-right", r.application_reference)}</div>`,
        "LOAN ORIGINATION",
      );
      return;
    }
    applicationOtpDialog(r);
    return;
  }
  if (type === "application-otp") {
    const code = Array.from(f.querySelectorAll("[data-otp-digit]"))
      .map((input) => input.value)
      .join("");
    if (!/^\d{6}$/.test(code)) throw new Error("Enter all 6 OTP digits.");
    r = await api(
      `applications/verification/${encodeURIComponent(id)}/verify/`,
      "POST",
      { code },
    );
    await reload();
    modal(
      "Application submitted",
      `<div class="payment-display success">${pillIcon("circle-check", "mint", 29)}<small>APPLICATION RECEIVED</small><h3 class="reference-result">${esc(r.application_reference)}</h3><p>Your email address has been successfully verified. Your vehicle loan application has been submitted successfully.</p></div><div class="button-row">${actBtn("upload", "Upload documents", "upload", r.application_reference, "btn-navy")}${actBtn("loan", "Track application", "arrow-right", r.application_reference)}</div>`,
      "LOAN ORIGINATION",
    );
    return;
  }
  if (type === "application-change-email") {
    r = await api(
      `applications/verification/${encodeURIComponent(id)}/change-email/`,
      "POST",
      { email: b.email },
    );
    applicationOtpDialog(r);
    toast(r.message);
    return;
  }
  if (type === "sales-lead") {
    r = await api("sales/leads/", "POST", b);
    window.dispatchEvent(new Event("lendora:sales-update"));
    closeModal();
    toast("Lead registered.");
    return;
  }
  if (type === "sales-lead-update") {
    r = await api("sales/leads/" + encodeURIComponent(id) + "/", "PATCH", b);
    window.dispatchEvent(new Event("lendora:sales-update"));
    closeModal();
    toast("Lead updated.");
    return;
  }
  if (type === "sales-interaction") {
    r = await api("sales/leads/" + encodeURIComponent(id) + "/interactions/", "POST", b);
    window.dispatchEvent(new Event("lendora:sales-update"));
    closeModal();
    toast("Customer interaction recorded.");
    return;
  }
  if (type === "sales-convert") {
    r = await api("sales/leads/" + encodeURIComponent(id) + "/convert/", "POST", b);
    await reload();
    window.dispatchEvent(new Event("lendora:sales-update"));
    modal(
      "Application submitted",
      `<div class="payment-display success">${pillIcon("circle-check", "mint", 29)}<small>APPLICATION RECEIVED</small><h3 class="reference-result">${esc(r.reference)}</h3><p>This application is now in the shared Loan Officer verification queue.</p></div><div class="button-row">${actBtn("upload", "Upload documents", "upload", r.reference, "btn-navy")}${actBtn("loan", "Track application", "arrow-right", r.reference)}</div>`,
      "LOS APPLICATION",
    );
    return;
  }
  if (type === "sales-target") {
    r = await api("sales/targets/", "POST", b);
    window.dispatchEvent(new Event("lendora:sales-update"));
    closeModal();
    toast(r.message || "Targets saved.");
    return;
  }
  if (type === "sales-dealer") {
    r = await api("sales/dealers/", "POST", b);
    window.dispatchEvent(new Event("lendora:sales-update"));
    closeModal();
    toast("Dealer registered for verification.");
    return;
  }
  if (type === "profile") {
    r = await api("me/", "PATCH", b);
    toast(r.message);
    return;
  }
  if (
    [
      "advance",
      "decision",
      "assign",
      "sanction",
      "accept",
      "resubmit",
      "notes",
      "disburse",
      "request-document",
    ].includes(type)
  ) {
    r = await api(`applications/${encodeURIComponent(id)}/${type}/`, "POST", b);
    toast(r.message || "Application updated.");
    loanDialog(id, type === "advance" ? "Review desk" : "Overview");
    return;
  }
  if (type === "upload") {
    if (f.dataset.replace) data.set("replace", f.dataset.replace);
    r = await api("documents/", "POST", data);
  } else if (type === "verify-document") {
    r = await api(
      "documents/" + encodeURIComponent(id) + "/review/",
      "POST",
      b,
    );
  } else if (type === "pay") {
    const a = byId("applications", id);
    r = await api("payments/", "POST", { id, due: a.due });
    receipt(r.reference);
    return;
  } else if (type === "user") {
    r = await api(
      "users/" + (id ? encodeURIComponent(id) + "/" : ""),
      id ? "PATCH" : "POST",
      { ...b, active: data.has("active") },
    );
  } else if (type === "product") {
    r = await api(
      "products/" + (id ? encodeURIComponent(id) + "/" : ""),
      id ? "PATCH" : "POST",
      { ...b, id: id || undefined, active: data.has("active") },
    );
  } else if (type === "proposal") {
    const proposed =
      b.kind === "Product pricing"
        ? { rate: b.rate, fee: b.fee }
        : {
            minScore: b.minScore,
            minIncome: b.minIncome,
            maxDti: b.maxDti,
            maxLtv: b.maxLtv,
          };
    r = await api("governance/", "POST", { ...b, proposed });
  } else if (type === "proposal-review") {
    r = await api("governance/" + encodeURIComponent(id) + "/", "POST", b);
  } else if (type === "ticket-new") {
    r = await api("tickets/", "POST", b);
  } else if (type === "reply") {
    r = await api("tickets/" + encodeURIComponent(id) + "/replies/", "POST", {
      ...b,
      resolve: data.has("resolve"),
    });
    ticket(id);
    toast(r.message);
    return;
  } else if (type === "new-role")
    r = await api("roles/", "POST", {
      name: b.name,
      base: b.base,
      permissions: data.getAll("capability"),
    });
  else if (type === "sms-check")
    r = await api("me/mobile/verify/", "POST", { code: b.code });
  else if (type === "branch") r = await api("branches/", "POST", b);
  else if (type === "bank-receive") {
    const a = byId("applications", id);
    r = await api("finance/receive/", "POST", {
      id,
      ...b,
      due: a.due,
      confirmed: data.has("confirmed"),
    });
    receipt(r.reference);
    return;
  } else if (type === "follow-up")
    r = await api("finance/follow-up/", "POST", { id, ...b });
  else if (type === "remind" || type === "reminders")
    r = await api(
      "finance/" + type + "/",
      "POST",
      id ? { id, due: byId("applications", id).due } : {},
    );
  else if (type === "bank-import") {
    if (!importRows.length)
      throw new Error("Choose and preview a valid CSV first.");
    r = await api("finance/import/", "POST", {
      rows: importRows,
      source: data.get("csv").name,
    });
  } else if (type === "bank-review") {
    const entry = d.finance.entries.find((e) => e.id === id);
    r = await api("finance/review/", "POST", {
      ...b,
      id,
      expectedStatus: entry.status,
    });
  }
  if (r) {
    closeModal();
    toast(r.message || "Changes saved.");
  }
}
function roleForm(base = "Loan Officer") {
  const list = S.data.roleCatalog[base] || [];
  modal(
    "Create a custom role",
    form(
      "new-role",
      field(
        "Role name",
        inp("name", "", "text", 'required minlength="3" maxlength="60"'),
      ) +
        field(
          "Permission template",
          select(
            "base",
            [
              "Loan Officer",
              "Credit Manager",
              "Finance Manager",
              "Branch Manager",
              "Customer Support Executive",
              "Sales Officer",
            ],
            base,
            'id="role-base"',
          ),
        ) +
        heading("Allowed permissions") +
        `<div class="role-checks">${list.map((p) => `<label class="check-field"><input type="checkbox" name="capability" value="${esc(p)}" ${p === "dashboard.read" ? "checked required" : ""}>${esc(p)}</label>`).join("")}</div>` +
        note(
          "A custom role may only remove permissions from this template. Final approval is never available to the officer template.",
          "shield-check",
        ),
      "Create role",
    ),
    "BOUNDED ROLE PERMISSIONS",
    true,
  );
}
export async function dialogChange(el) {
  if (el.id === "role-base") roleForm(el.value);
  if (el.id === "auth-role") showAuth(authMode, el.value);
  if (el.id === "apply-product") {
    const p = byId("products", el.value);
    draft.product = p.id;
    draft.amount = Math.max(
      p.min,
      Math.min(p.max, Number($("[name=amount]").value)),
    );
    draft.tenure = Math.max(
      p.minTerm,
      Math.min(p.maxTerm, Number($("[name=tenure]").value)),
    );
    applyForm();
  }
  if (el.id === "credit-decision")
    $("#approval-fields").hidden = el.value !== "Approved";
  if (el.id === "proposal-kind")
    propose($("#proposal-product")?.value || "", el.value);
  if (el.id === "proposal-product") propose(el.value);
  if (el.name === "file" && el.files?.[0])
    $("#file-label").textContent = el.files[0].name;
  if (el.id === "csv-upload") {
    importRows = [];
    const file = el.files?.[0];
    if (!file) return;
    try {
      if (file.size > 300 * 1024)
        throw new Error("Choose a CSV smaller than 300 KB.");
      const { parseBankCSV } = await import("./csv.js");
      importRows = parseBankCSV(await file.text());
      $("#import-preview").innerHTML =
        `<div class="line-heading"><h3>Statement preview</h3><span>${importRows.length} entries</span></div>` +
        table(
          ["Bank reference", "Receipt", "Amount", "Date"],
          importRows
            .slice(0, 5)
            .map((r) => [
              esc(r.reference),
              esc(r.receipt || "—"),
              money(r.amount),
              esc(r.settledOn),
            ]),
        );
    } catch (e) {
      $("#import-preview").innerHTML = note(e.message, "circle-alert", "warm");
    }
  }
}
export function dialogInput(el) {
  if (el.dataset.otpDigit !== undefined) {
    const digits = document.querySelectorAll("[data-otp-digit]");
    const value = el.value.replace(/\D/g, "");
    if (value.length > 1) {
      value.slice(0, digits.length).split("").forEach((digit, index) => {
        digits[index].value = digit;
      });
      digits[Math.min(value.length, digits.length) - 1]?.focus();
    } else {
      el.value = value;
      if (value) digits[Number(el.dataset.otpDigit) + 1]?.focus();
    }
    return;
  }
  if (el.name === "panNumber") {
    el.value = el.value.replace(/\s+/g, "").toUpperCase();
    draft.panNumber = el.value;
    return;
  }
  if (el.name === "pan") {
    el.value = el.value.replace(/\s+/g, "").toUpperCase();
    return;
  }
  if (el.id === "quick-search") {
    searchResults(el.value);
    return;
  }
  if (
    el.closest("form[data-form=application]") &&
    step === 0 &&
    $("#wizard-emi")
  )
    $("#wizard-emi").textContent = money(
      emi(
        Number($("[name=amount]").value),
        byId("products", draft.product).rate,
        Number($("[name=tenure]").value),
      ),
    );
}
export function specialClick(el) {
  if (el.dataset.passwordToggle) {
    const input = el.closest(".password-shell")?.querySelector(
      `input[name="${el.dataset.passwordToggle}"]`,
    );
    if (input) {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      el.setAttribute("aria-label", show ? "Hide password" : "Show password");
      el.innerHTML = ic(show ? "eye-off" : "eye", 16);
      icons();
    }
    return true;
  }
  if (el.dataset.caseTab) {
    loanDialog(el.dataset.id, el.dataset.caseTab);
    return true;
  }
  if (el.dataset.category) {
    const p = S.data.products.find(
      (p) => p.active && p.category === el.dataset.category,
    );
    if (p) {
      draft.product = p.id;
      draft.amount = Math.max(p.min, Math.min(p.max, draft.amount));
      draft.tenure = Math.min(draft.tenure, p.maxTerm);
      applyForm();
    }
    return true;
  }
  return false;
}
