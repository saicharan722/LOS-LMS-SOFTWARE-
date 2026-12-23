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
  pageTitle,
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
  tabs,
  emi,
} from "./core.js";
import { overview, trend } from "./overview.js";
const total = (xs, key) => xs.reduce((s, x) => s + Number(x[key] || 0), 0);
const arrow = (act, id, label = "View") =>
  `<button class="row-link" data-act="${act}" data-id="${esc(id)}">${esc(label)}${ic("chevron-right", 12)}</button>`;
const FINANCE_AUDIT_ROLES = [
  "CFO",
  "Finance Manager",
  "Accounts Manager",
  "Accounts Executive",
  "Accounts Payable Executive",
  "Accounts Receivable Executive",
  "Treasury Manager",
  "Budget Manager",
  "Internal Auditor",
  "Audit Manager",
  "Compliance Officer",
];
const FDA_ADMIN_ROLES = [
  "Administrator",
  "Super Administrator",
  "System Administrator",
];
const CUSTOMER_DEMO_PAGES = [
  "Advance EMI Payment",
  "Loan Foreclosure & Closure",
];
export function isCustomerDemoPreview() {
  return (
    S.data?.demo === true &&
    (S.data?.role === "Customer" || FDA_ADMIN_ROLES.includes(S.data?.role)) &&
    S.portalContext !== "finance_audit"
  );
}
export function groups(r) {
  const withProfile = (portalGroups) => {
    const accountGroup = portalGroups.find(([label]) => label === "ACCOUNT");
    if (accountGroup) accountGroup[1].push(["My profile", "user-round"]);
    else portalGroups.push(["ACCOUNT", [["My profile", "user-round"]]]);
    return portalGroups;
  };
  if (
    S.portalContext === "finance_audit" &&
    (FINANCE_AUDIT_ROLES.includes(r) || FDA_ADMIN_ROLES.includes(r))
  )
    return withProfile([
      [
        "FINANCE & AUDIT",
        [
          ["Finance & Audit Dashboard", "layout-dashboard"],
          ["LOS Disbursements", "landmark"],
          ["LMS EMI Collections", "wallet-cards"],
          ["Advance EMI Transactions", "credit-card"],
          ["Advance EMI Audit Log", "scroll-text"],
          ...(S.data.capabilities?.includes("users.manage")
            ? [["Registration Requests", "user-round-check"]]
            : []),
        ],
      ],
    ]);
  if (r === "Collection Manager")
    return [
      [
        "COLLECTION WORKSPACE",
        [
          ["Dashboard", "layout-dashboard"],
          ["Customer Management", "users-round"],
          ["EMI Collections", "wallet-cards"],
          ["Overdue Accounts", "circle-alert"],
          ["Follow-ups", "phone-call"],
          ["Field Visits", "map-pin"],
          ...(r === "Collection Manager" ? [
            ["Collection Officers", "user-cog"],
            ["Assignments", "list-checks"],
            ["Collection Targets", "target"],
            ["Escalations", "shield-alert"],
          ] : []),
        ],
      ],
      [
        "INTELLIGENCE",
        [
          ["Reports", "chart-no-axes-combined"],
          ["Notifications", "bell"],
          ["My profile", "user-round"],
        ],
      ],
    ];
  if (r === "Branch Manager")
    return [
      [
        "BRANCH WORKSPACE",
        [
          ["Dashboard", "layout-dashboard"],
          ["All Branches", "map"],
          ["Branch Overview", "building-2"],
          ["Employee Management", "user-cog"],
          ["Customer Management", "users-round"],
          ["Loan Applications", "files"],
          ["Sales Performance", "chart-line"],
          ["Loan Operations", "clipboard-check"],
          ["Disbursement Monitoring", "landmark"],
          ["Loan Disbursement Management", "badge-check"],
          ["Collection Monitoring", "wallet"],
          ["Loan Foreclosure Management", "file-check-2"],
        ],
      ],
      [
        "INTELLIGENCE",
        [
          ["Dealer Management", "store"],
          ["Escalations", "shield-alert"],
          ["Reports & Analytics", "chart-no-axes-combined"],
          ["Notifications", "bell"],
          ["My profile", "user-round"],
        ],
      ],
    ];
  if (r === "Customer Support Executive")
    return [
      [
        "SERVICE DESK",
        [
          ["Dashboard", "layout-dashboard"],
          ["Support center", "messages-square"],
          ["Notifications", "bell"],
          ["My profile", "user-round"],
        ],
      ],
    ];
  if (r === "Customer")
    return [
      [
        "WORKSPACE",
        [
          ["Dashboard", "layout-dashboard"],
          ["Applications", "files"],
          ["Loan accounts", "layers-3"],
          ["Payments", "wallet"],
          ["Advance EMI Payment", "calendar-plus"],
          ["Loan Foreclosure & Closure", "file-check-2"],
          ["Documents", "folder-closed"],
        ],
      ],
      [
        "TOOLS & SERVICES",
        [
          ["Loan products", "landmark"],
          ["EMI calculator", "calculator"],
          ["Statements", "notebook-tabs"],
        ],
      ],
      ["ACCOUNT", [["My profile", "user-round"]]],
    ];
  if (r === "Sales Officer")
    return [
      [
        "SALES WORKSPACE",
        [
          ["Dashboard", "layout-dashboard"],
          ["Sales leads", "contact-round"],
          ["Applications", "files"],
          ["Documents", "folder-closed"],
          ["Dealer network", "store"],
        ],
      ],
      [
        "PERFORMANCE",
        [
          ["Performance", "chart-no-axes-combined"],
          ["Reports", "file-chart-column"],
          ["My profile", "user-round"],
        ],
      ],
    ];
  if (r === "Finance Manager")
    return withProfile([
      [
        "WORKSPACE",
        [
          ["Dashboard", "layout-dashboard"],
          ["Applications", "files"],
          ["Disbursements", "landmark"],
          ["Loan Disbursement Payment", "landmark"],
          ["Collections", "calendar-check"],
          ["Reconciliation", "list-checks"],
          ["Advance EMI Transactions", "credit-card"],
          ["Loan Foreclosure Management", "file-check-2"],
        ],
      ],
      [
        "LOAN MANAGEMENT",
        [
          ["Loan accounts", "layers-3"],
          ["Payments", "wallet"],
          ["Statements", "notebook-tabs"],
        ],
      ],
      [
        "INTELLIGENCE",
        [
          ["Reports", "chart-no-axes-combined"],
          ["Audit log", "scroll-text"],
        ],
      ],
    ]);
  const workspaceGroups = [
    [
      "WORKSPACE",
      [
        ["Dashboard", "layout-dashboard"],
        ["Applications", "files"],
        ["Customers", "users-round"],
        ["Documents", "folder-closed"],
      ],
    ],
    [
      "LOAN OPERATIONS",
      [
        ["Loan accounts", "layers-3"],
        ["Payments", "wallet"],
        ["Credit review", "shield-check"],
        ["Sanctions", "file-badge"],
      ],
    ],
    [
      "MANAGEMENT",
      ["Administrator", "Super Administrator", "System Administrator"].includes(r)
        ? [
            ["Reports", "chart-no-axes-combined"],
          ["All Branches", "map"],
            ["Disbursement Oversight", "shield-check"],
          ...(S.data.capabilities?.includes("users.manage")
            ? [["Registration Requests", "user-round-check"]]
            : []),
            ["Administration", "settings-2"],
          ]
        : [
            ["Reports", "chart-no-axes-combined"],
            ["Loan products", "landmark"],
            ["My profile", "user-round"],
          ],
    ],
  ];
  if (isCustomerDemoPreview() && FDA_ADMIN_ROLES.includes(r))
    workspaceGroups.push([
      "CUSTOMER DEMO PREVIEW",
      [
          ["Advance EMI Payment", "calendar-plus"],
          ["Loan Foreclosure & Closure", "file-check-2"],
      ],
    ]);
  return withProfile(workspaceGroups);
}
export const titles = {
  Dashboard: "Workspace overview",
  "Finance & Audit Dashboard": "Finance & Audit Dashboard",
  "LOS Disbursements": "LOS Disbursements",
  "LMS EMI Collections": "LMS EMI Collections",
  "Registration Requests": "Employee Registration Requests",
  "All Branches": "Branch directory",
  Applications: "Applications",
  Documents: "Document vault",
  "Loan accounts": "Loan accounts",
  Payments: "EMI & payments",
  "Advance EMI Payment": "Advance EMI payment",
  "Loan Foreclosure & Closure": "Loan foreclosure and closure",
  "Loan Foreclosure Management": "Loan foreclosure management",
  "Advance EMI Transactions": "Advance EMI transactions",
  "Advance EMI Audit Log": "Advance EMI audit log",
  "Support center": "Support center",
  "Loan products": "Loan products",
  Customers: "Customer directory",
  "Credit review": "Credit review",
  Sanctions: "Sanction management",
  Administration: "Administration",
  Reports: "Reports & analytics",
  Statements: "Loan statements",
  Collections: "Collections",
  Reconciliation: "Reconciliation",
  Disbursements: "Disbursements",
  "Loan Disbursement Payment": "Demo loan disbursement payment",
  "My profile": "My profile",
  "EMI calculator": "EMI calculator",
  "Audit log": "Audit log",
  Notifications: "Notifications",
  "Branch Overview": "Branch overview",
  "Employee Management": "Branch employee management",
  "Customer Management": "Branch customer management",
  "Loan Applications": "Branch loan applications",
  "Sales Performance": "Branch sales performance",
  "Loan Operations": "Branch loan operations",
  "Disbursement Monitoring": "Disbursement monitoring",
  "Loan Disbursement Management": "Branch disbursement approvals",
  "Disbursement Oversight": "Head Office disbursement oversight",
  "Collection Monitoring": "Collection monitoring",
  "Dealer Management": "Dealer management",
  Escalations: "Branch escalations",
  "Reports & Analytics": "Branch reports and analytics",
  "Customer Management": "Customer collection management",
  "EMI Collections": "EMI collection management",
  "Overdue Accounts": "Overdue and delinquency",
  "Collection Officers": "Collection officer management",
  Assignments: "Collection assignments",
  "Follow-ups": "Customer follow-ups",
  "Field Visits": "Field collection visits",
  "Collection Targets": "Collection targets",
  Escalations: "Escalation management",
  "Sales leads": "Customer leads",
  "Dealer network": "Dealers & showrooms",
  Performance: "Sales performance",
};
export function allowed(page) {
  const r = S.data.role;
  const financeAuditPages = [
    "Finance & Audit Dashboard",
    "LOS Disbursements",
    "LMS EMI Collections",
    "Advance EMI Transactions",
    "Advance EMI Audit Log",
    "Registration Requests",
    "My profile",
    "Notifications",
  ];
  if (
    S.portalContext === "finance_audit" &&
    !financeAuditPages.includes(page)
  )
    return false;
  if (
    S.portalContext !== "finance_audit" &&
    [
      "Finance & Audit Dashboard",
      "LOS Disbursements",
      "LMS EMI Collections",
      "Registration Requests",
    ].includes(page)
  )
    return false;
  if (
    S.portalContext === "finance_audit" &&
    [
      "Finance & Audit Dashboard",
      "LOS Disbursements",
      "LMS EMI Collections",
    ].includes(page)
  )
    return (
      (FINANCE_AUDIT_ROLES.includes(r) || FDA_ADMIN_ROLES.includes(r)) &&
      S.data.capabilities?.includes(
        page === "Finance & Audit Dashboard"
          ? "finance.dashboard.read"
          : "finance.records.read",
      )
    );
  if (
    isCustomerDemoPreview() &&
    FDA_ADMIN_ROLES.includes(r) &&
    CUSTOMER_DEMO_PAGES.includes(page)
  )
    return true;
  if (page === "Registration Requests")
    return (
      S.portalContext === "finance_audit" &&
      FDA_ADMIN_ROLES.includes(r) &&
      S.data.capabilities?.includes("users.manage")
    );
  if (page === "Loan Disbursement Payment")
    return (
      r === "Finance Manager" &&
      S.data.demoDisbursementPaymentsEnabled === true &&
      S.data.capabilities?.includes("finance.disbursement.prepare")
    );
  if (page === "All Branches")
    return (
      r === "Branch Manager" ||
      ["Administrator", "Super Administrator", "System Administrator"].includes(r)
    );
  const cap = {
    Dashboard: "dashboard.read",
    Applications: "applications.read",
    "Loan accounts": "accounts.read",
    Payments: "payments.read",
    "Advance EMI Payment": "payments.pay",
    "Advance EMI Transactions": "finance.records.read",
    "Loan Foreclosure Management": "finance.records.read",
    "Advance EMI Audit Log": "audit.read",
    Customers: "customers.read",
    Documents: "documents.read",
    "Credit review": "applications.decide",
    Sanctions: "applications.sanction",
    Reports: "reports.read",
    Administration: "users.manage",
    "Audit log": "audit.read",
    Statements: "reports.read",
    "Loan products": "products.read",
    Collections: "finance.followup",
    Reconciliation: "finance.reconcile",
    Disbursements: "finance.disbursement.prepare",
    "Loan Disbursement Management": "disbursement.approve",
    "Disbursement Oversight": "branches.manage",
    "Branch Overview": "dashboard.read",
    "Employee Management": "customers.read",
    "Customer Management": "customers.read",
    "Loan Applications": "applications.read",
    "Sales Performance": "reports.read",
    "Loan Operations": "applications.read",
    "Disbursement Monitoring": "applications.read",
    "Collection Monitoring": "reports.read",
    "Dealer Management": "reports.read",
    Escalations: "reports.read",
    "Reports & Analytics": "reports.read",
    "Customer Management": "customers.read",
    "EMI Collections": "accounts.read",
    "Overdue Accounts": "accounts.read",
    "Collection Officers": "collection.manage",
    Assignments: "collection.assign",
    "Follow-ups": "collection.followup",
    "Field Visits": "collection.visit",
    "Collection Targets": "collection.target",
    Escalations: "collection.escalate",
    "Sales leads": "sales.manage",
    "Dealer network": "dealers.read",
    Performance: "sales.manage",
  }[page];
  if (
    cap &&
    !S.data.capabilities?.includes(cap) &&
    !(
      page === "Credit review" &&
      S.data.capabilities?.includes("applications.review")
    )
  )
    return false;
  if (
    [
      "Dashboard",
      "Notifications",
      "My profile",
      "Support center",
      "EMI calculator",
    ].includes(page)
  )
    return true;
  if (["Administration", "Audit log"].includes(page))
    return (
      r === "Administrator" || (r === "Finance Manager" && page === "Audit log")
    );
  if (page === "Loan accounts" && r === "Branch Manager") return true;
  if (
    page === "Loan Foreclosure Management" &&
    r === "Branch Manager" &&
    S.data.capabilities?.includes("accounts.read")
  )
    return true;
  if (r === "Branch Manager")
    return [
      "Dashboard",
      "All Branches",
      "Branch Overview",
      "Employee Management",
      "Customer Management",
      "Loan Applications",
      "Sales Performance",
      "Loan Operations",
      "Disbursement Monitoring",
      "Loan Disbursement Management",
      "Collection Monitoring",
      "Loan Foreclosure Management",
      "Dealer Management",
      "Escalations",
      "Reports & Analytics",
      "Notifications",
      "My profile",
    ].includes(page);
  if (["Disbursements", "Collections", "Reconciliation"].includes(page))
    return ["Administrator", "Finance Manager"].includes(r);
  if (r === "Finance Manager")
    return [
      "Applications",
      "Loan accounts",
      "Payments",
      "Statements",
      "Reports",
      "Advance EMI Transactions",
      "Advance EMI Audit Log",
      "Loan Foreclosure Management",
    ].includes(page);
  if (r === "Customer")
    return [
      "Applications",
      "Documents",
      "Loan accounts",
      "Payments",
      "Advance EMI Payment",
      "Loan Foreclosure & Closure",
      "Statements",
      "Loan products",
    ].includes(page);
  if (r === "Collection Manager")
    return [
      "Dashboard",
      "Customer Management",
      "EMI Collections",
      "Overdue Accounts",
      "Follow-ups",
      "Field Visits",
      "Notifications",
      "My profile",
      "Reports",
      "Collection Officers",
      "Assignments",
      "Collection Targets",
      "Escalations",
    ].includes(page);
  if (r === "Sales Officer")
    return [
      "Applications",
      "Documents",
      "Reports",
      "Sales leads",
      "Dealer network",
      "Performance",
    ].includes(page);
  return Object.hasOwn(titles, page);
}
export function metrics(items) {
  return `<div class="inline-metrics">${items.map(([title, value, sub, tone]) => `<div><small><i class="${tone || "blue"}"></i>${esc(title)}</small><strong>${esc(value)}</strong><span>${esc(sub || "")}</span></div>`).join("")}</div>`;
}
function salesPortal() {
  const dashboard = S.salesDashboard || { metrics: {}, leads: [], applications: [], products: [] };
  const m = dashboard.metrics;
  if (S.page === "Sales leads") {
    const leads = S.salesLeads.filter((lead) =>
      match(lead.name + lead.mobile + lead.email + lead.dealer_name + lead.status_label),
    );
    const statuses = [
      ["new", "New Lead"],
      ["contacted", "Contacted"],
      ["interested", "Interested"],
      ["follow_up", "Follow-up Required"],
      ["documents_pending", "Documents Pending"],
      ["application_created", "Application Created"],
      ["not_interested", "Not Interested"],
      ["converted", "Converted"],
    ];
    return pageTitle(
      "Customer leads",
      "Manage prospects, record customer conversations, and submit qualified auto-loan applications.",
      actBtn("sales-lead-new", "Register lead", "user-round-plus", "", "btn-navy"),
    ) +
      toolbar("Search customers, dealers, or lead status…", statuses.map((item) => item[1])) +
      table(
        ["Customer", "Vehicle requirement", "Loan request", "Follow-up", "Status", "Actions"],
        leads
          .filter((lead) => S.filter === "All statuses" || lead.status_label === S.filter)
          .map((lead) => [
            person(lead.name, lead.mobile + (lead.email ? " · " + lead.email : "")),
            cell(lead.manufacturer + " " + lead.vehicle_model, lead.vehicle_type.replaceAll("_", " ")),
            money(lead.requested_amount),
            lead.follow_up_at ? fmtDate(lead.follow_up_at, true) : "—",
            badge(lead.status_label),
            `${actBtn("sales-lead-edit", "Update", "pencil", lead.id)}${actBtn("sales-interaction", "Log contact", "messages-square", lead.id)}${lead.application_reference ? `<small>${esc(lead.application_reference)}</small>${actBtn("upload", "Upload documents", "upload", lead.application_reference)}` : actBtn("sales-convert", "Submit application", "arrow-up-right", lead.id, "btn-navy")}`,
          ]),
        "No leads assigned",
      );
  }
  if (S.page === "Dealer network") {
    const dealers = S.salesDealers.filter((dealer) =>
      match(dealer.name + dealer.contact_name + dealer.contact_phone + dealer.address),
    );
    return pageTitle(
      "Dealers & showrooms",
      "Maintain dealer contact information and record showroom referrals.",
      actBtn("sales-dealer-new", "Register dealer", "plus", "", "btn-navy"),
    ) +
      toolbar("Search dealer, contact, or address…") +
      table(
        ["Dealer", "Contact", "Phone / email", "Branch", "Verification"],
        dealers.map((dealer) => [
          cell(dealer.name, dealer.address),
          esc(dealer.contact_name || "—"),
          cell(dealer.contact_phone || "—", dealer.contact_email),
          esc(dealer.branch || "—"),
          badge(dealer.status === "verified" ? "Verified" : "Pending verification"),
        ]),
        "No dealers registered",
      );
  }
  if (S.page === "Performance") {
    const target = S.salesTargets || {};
    return pageTitle(
      "Sales performance",
      "Review lead conversion, application outcomes, and monthly targets.",
      `${actBtn("sales-report-daily-leads-xlsx", "Daily leads · Excel", "file-spreadsheet")}${actBtn("sales-report-daily-leads-pdf", "Daily leads · PDF", "file-text")}${actBtn("sales-report-applications-xlsx", "Applications · Excel", "file-spreadsheet")}${actBtn("sales-report-applications-pdf", "Applications · PDF", "file-text")}${actBtn("sales-report-dealers-xlsx", "Dealers · Excel", "store")}${actBtn("sales-report-dealers-pdf", "Dealers · PDF", "file-text")}`,
    ) +
      metrics([
        ["Daily target", String(m.daily_target || 0), "leads per day"],
        ["Weekly target", String(m.weekly_target || 0), "leads per week"],
        ["Monthly target", String(m.monthly_lead_target || 0), `${m.achieved_leads || 0} generated this month`, "mint"],
        ["Target achievement", `${m.monthly_target_achievement || 0}%`, "Monthly lead target progress"],
        ["Lead conversion", `${m.conversion_ratio || 0}%`, `${m.applications_created || 0} applications created`, "amber"],
        ["Approved amount", compact(Number(m.approved_loan_amount || 0)), "Credit-team decisions only", "mint"],
        ["Disbursed amount", compact(Number(m.disbursed_loan_amount || 0)), "Finance-confirmed disbursements"],
      ]) +
      `<form class="panel padded" data-form="sales-target"><h2>Monthly sales targets</h2><p class="section-sub">Set your activity targets. Loan decisions and disbursements remain with authorized teams.</p><div class="form-columns">${field("Daily lead target", inp("daily_target", target.daily_target || 0, "number", 'required min="0" max="1000000"'))}${field("Weekly lead target", inp("weekly_target", target.weekly_target || 0, "number", 'required min="0" max="1000000"'))}${field("Monthly lead target", inp("monthly_target", target.monthly_target || 0, "number", 'required min="0" max="1000000"'))}${field("Monthly loan amount target (₹)", inp("monthly_amount_target", target.monthly_amount_target || 0, "number", 'required min="0"'))}</div><div class="form-error" hidden></div><div class="form-actions"><button class="action-btn btn-navy" type="submit">${ic("check", 14)}Save targets</button></div></form>`;
  }
  return pageTitle(
    "Sales Officer dashboard",
    "Lead activity, application progress, customer reminders, and sales targets.",
    actBtn("sales-lead-new", "Register lead", "user-round-plus", "", "btn-navy"),
  ) +
    metrics([
      ["Total leads", String(m.total_leads || 0), `${m.new_enquiries || 0} new enquiries`],
      ["Qualified leads", String(m.qualified_leads || 0), "Interested and follow-up required"],
      ["Applications submitted", String(m.applications_submitted || 0), `${m.applications_pending || 0} pending verification`, "amber"],
      ["Approved", String(m.applications_approved || 0), "Credit decision recorded", "mint"],
      ["Disbursed", String(m.applications_disbursed || 0), compact(Number(m.disbursed_loan_amount || 0)), "mint"],
      ["Today's follow-ups", String(m.followups_today || 0), `${m.meetings_today || 0} scheduled meetings`, "amber"],
      ["Conversion ratio", `${m.conversion_ratio || 0}%`, `${m.applications_created || 0} applications created`],
    ]) +
    `<div class="insights-grid"><section class="panel"><div class="panel-heading"><div><h2>Follow-up queue</h2><p>Your scheduled customer contacts</p></div>${navBtn("Sales leads", "All leads")}</div>${table(["Customer", "Vehicle", "Follow-up", "Status"], (dashboard.leads || []).slice(0, 6).map((lead) => [person(lead.name, lead.mobile), esc(lead.vehicle_type.replaceAll("_", " ")), lead.follow_up_at ? fmtDate(lead.follow_up_at) : "—", badge(lead.status_label)]), "No leads assigned")}</section><section class="panel"><div class="panel-heading"><div><h2>Application progress</h2><p>Submitted applications in the shared Loan Officer queue</p></div>${navBtn("Applications", "Track applications")}</div>${table(["Reference", "Customer", "Stage", "Requested amount"], (dashboard.applications || []).map((app) => [esc(app.reference), esc(app.customer), badge(app.stage), money(app.amount)]), "No applications submitted")}</section></div>`;
}
export function toolbar(placeholder, statuses = [], extra = "") {
  return `<div class="list-toolbar"><label class="list-search">${ic("search", 15)}<input id="list-search" type="search" value="${esc(S.q)}" placeholder="${esc(placeholder)}" aria-label="${esc(placeholder)}"></label><div>${statuses.length ? `<label class="filter-select">${ic("list-filter", 13)}<select aria-label="Filter status" data-setting="filter">${options(["All statuses", ...new Set(statuses)], S.filter)}</select></label>` : ""}${extra}</div></div>`;
}
export function paged(cols, rows, none) {
  const count = rows.length,
    pages = Math.max(1, Math.ceil(count / 7));
  S.pageNo = Math.min(S.pageNo, pages - 1);
  const start = S.pageNo * 7;
  return (
    table(cols, rows.slice(start, start + 7), none) +
    `<div class="list-pager"><span>${count ? `${start + 1}–${Math.min(start + 7, count)} of ${count} records` : "0 records"}</span><div><button data-page-no="${S.pageNo - 1}" aria-label="Previous page" ${S.pageNo === 0 ? "disabled" : ""}>${ic("chevron-left", 13)}</button><span>${S.pageNo + 1} / ${pages}</span><button data-page-no="${S.pageNo + 1}" aria-label="Next page" ${S.pageNo + 1 >= pages ? "disabled" : ""}>${ic("chevron-right", 13)}</button></div></div>`
  );
}
const match = (text) => String(text).toLowerCase().includes(S.q.toLowerCase());
function applicationList() {
  const d = S.data,
    credit = S.page === "Credit review",
    sanction = S.page === "Sanctions",
    customer = d.role === "Customer";
  let xs = d.applications.filter((a) =>
    sanction
      ? ["Approved", "Sanctioned", "Accepted", "Disbursed", "Repaid"].includes(
          a.stage,
        )
      : true,
  );
  const ready = xs.filter((a) => a.stage === "Awaiting decision"),
    approved = xs.filter((a) =>
      ["Approved", "Sanctioned", "Accepted", "Disbursed", "Repaid"].includes(
        a.stage,
      ),
    ),
    review =
      xs.length -
      approved.length -
      xs.filter((a) => a.stage === "Rejected").length;
  const filtered = xs
    .filter(
      (a) =>
        match([a.id, a.product, owner(a.owner), a.officer].join(" ")) &&
        (S.filter === "All statuses" || S.filter === a.stage),
    )
    .sort((a, b) =>
      S.sort === "Highest amount"
        ? b.amount - a.amount
        : S.sort === "Priority first"
          ? ["Urgent", "High", "Normal"].indexOf(a.priority) -
            ["Urgent", "High", "Normal"].indexOf(b.priority)
          : b.date.localeCompare(a.date),
    );
  return (
    pageTitle(
      titles[S.page],
      credit
        ? "Assess affordability, review recommendations, and record credit decisions."
        : sanction
          ? "Track approved terms, customer acceptance, and disbursement."
          : "Manage every loan request from submission through disbursement.",
      customer
        ? actBtn("apply", "New application", "plus", "", "btn-navy")
        : credit && d.capabilities.includes("policy.review")
          ? actBtn("policy-desk", "Credit policy", "sliders-horizontal")
          : actBtn("export-apps", "Export register", "download"),
    ) +
    metrics([
      [
        sanction ? "Sanctioned cases" : "Total applications",
        xs.length,
        "Across your workspace",
      ],
      [
        credit ? "Awaiting decision" : "In review",
        credit ? ready.length : review,
        "In the origination pipeline",
        "amber",
      ],
      ["Approved", approved.length, "Including active loan accounts", "mint"],
      [
        "Rejected",
        xs.filter((a) => a.stage === "Rejected").length,
        "Closed credit decisions",
        "lavender",
      ],
    ]) +
    `<section class="panel"><div class="panel-heading"><div><h2>${credit ? "Credit assessment register" : sanction ? "Sanction register" : "Application register"}</h2><p>Select an application to review its full case file.</p></div></div>${toolbar(
      "Search borrower or reference…",
      xs.map((a) => a.stage),
      `<select class="compact-select" data-setting="sort" aria-label="Sort applications">${options(["Newest first", "Highest amount", "Priority first"], S.sort)}</select>`,
    )}${paged(
      [
        "Borrower / reference",
        "Loan product",
        "Requested",
        credit ? "Risk" : "Submitted",
        "Status",
        "",
      ],
      filtered.map((a, i) => [
        person(owner(a.owner), a.id, i),
        esc(a.product),
        `<strong>${money(a.amount)}</strong>`,
        credit ? badge((a.assessment?.risk || "—") + " risk") : fmtDate(a.date),
        badge(a.stage),
        arrow("loan", a.id, "Review"),
      ]),
    )}</section>`
  );
}
function accounts() {
  const d = S.data,
    as = d.applications.filter((a) =>
      ["Disbursed", "Repaid"].includes(a.stage),
    );
  return (
    pageTitle(
      "Loan accounts",
      "Balances, contracted terms, and repayment schedules in one place.",
      navBtn("Statements", "View statements"),
    ) +
    `<div class="balance-band">${pillIcon("wallet", "blue", 23)}<div><span>OUTSTANDING PRINCIPAL</span><strong>${money(total(as, "outstanding"))}</strong></div><b>${as.length} accounts</b></div>` +
    toolbar("Search loan accounts…") +
    `<div class="product-grid">${as
      .filter((a) => match(a.product + a.id + owner(a.owner)))
      .map(
        (a) =>
          `<section class="panel product-tile"><div class="tile-top">${pillIcon("car-front", "lavender", 22)}${badge(a.stage === "Repaid" ? "Repaid" : "Active")}</div><small class="eyebrow">${esc(a.id)}</small><h2>${esc(a.product)}</h2><p>${esc(owner(a.owner))}</p><div class="loan-amount"><span>Outstanding balance</span><strong>${money(a.outstanding)}</strong></div>${facts(
            [
              ["Monthly EMI", money(a.emi)],
              ["Annual rate", a.rate + "% p.a."],
              ["Next payment", fmtDate(a.due)],
            ],
          )}<div class="tile-actions">${actBtn("schedule", "Schedule", "calendar-days", a.id)}${d.role === "Customer" && a.outstanding ? actBtn("pay", "PAY EMI NOW", "arrow-right", a.id, "btn-navy") : actBtn("loan", "Account details", "arrow-right", a.id)}</div></section>`,
      )
      .join("")}</div>` +
    (!as.length
      ? `<section class="panel">${empty("No active loans yet", "Your loan account will appear here after disbursement.")}</section>`
      : "")
  );
}
function products() {
  const d = S.data,
    cat = S.tab || "All products",
    p = d.products.filter(
      (p) => (cat === "All products" || p.category === cat) && match(p.name),
    );
  return (
    pageTitle(
      "Loan products",
      "Explore the available POTLA Auto Loan products, with transparent terms and repayment options.",
      d.role === "Administrator"
        ? actBtn("product-edit", "Create product", "plus", "", "btn-navy")
        : "",
    ) +
    `<div class="filter-line">${tabs(
      [
        ["All products", "All products", d.products.length],
        ["POTLA Auto Loan", "Auto loans"],
      ],
      cat,
    )}${toolbar("Find a product…")}</div><div class="product-grid">${p.map((x) => `<section class="panel product-tile"><div class="tile-top">${pillIcon("car-front", "lavender", 22)}<span class="tiny-tag">${esc(x.category)}</span></div><h2>${esc(x.name)}</h2><p>${esc(x.description)}</p><div class="rate-big">${x.rate.toFixed(2)}<small>% p.a.</small></div><div class="tile-spec"><span>Up to <b>${compact(x.max)}</b></span><span><b>${x.maxTerm / 12} years</b> tenure</span></div><button class="action-btn btn-lightline w-100" data-act="product" data-id="${esc(x.id)}">View product details${ic("arrow-right", 14)}</button></section>`).join("")}</div>` +
    (!p.length ? empty("No matching products") : "")
  );
}
function docs() {
  const d = S.data,
    ds = d.documents.filter(
      (x) =>
        match(x.name + x.app + x.category) &&
        (S.filter === "All statuses" || S.filter === x.status),
    );
  return (
    pageTitle(
      "Document vault",
      "Private application files, verification remarks, and document history.",
      d.role === "Customer"
        ? actBtn("upload", "Upload document", "upload", "", "btn-navy")
        : "",
    ) +
    `<div class="security-strip">${ic("shield-check", 22)}<div><strong>Secure document storage</strong><p>Only the customer and authorized reviewers can access these files.</p></div></div><section class="panel">${toolbar(
      "Search documents…",
      d.documents.map((x) => x.status),
    )}${paged(
      ["Document", "Application", "Uploaded", "Verification", ""],
      ds.map((x) => [
        `<span class="person-cell">${pillIcon("file-text", "lavender")}${cell(x.name, x.category + " · " + Math.ceil(x.size / 1024) + " KB")}</span>`,
        esc(x.app),
        fmtDate(x.date),
        badge(x.status),
        arrow("document", x.id, "Details"),
      ]),
    )}</section>`
  );
}
function paymentPage() {
  const d = S.data,
    ps = d.payments
      .filter((p) => match(p.id + p.product + p.app))
      .sort((a, b) => b.date.localeCompare(a.date)),
    as = d.applications
      .filter((a) => a.stage === "Disbursed")
      .sort((a, b) => a.due.localeCompare(b.due));
  const tab = S.tab || "Payment history";
  const customerEMIPanel =
    d.role === "Customer" && !isCustomerDemoPreview()
      ? (() => {
          const schedules = S.customerEMISchedules || [];
          const schedulePanels = schedules.map((account) => {
            const rows = (account.schedule || []).map((item) => {
              const outstanding = Math.max(
                0,
                Number(item.emi_amount) - Number(item.paid_amount || 0),
              );
              const status =
                item.status === "Paid"
                  ? "PAID"
                  : item.status === "Overdue"
                    ? "OVERDUE"
                    : item.status.toUpperCase();
              const payAction = item.payable
                ? `${item.reserved ? badge("PAYMENT PENDING") : ""}<button type="button" class="action-btn btn-navy" data-act="customer-emi-confirm" data-account="${esc(account.account_number)}" data-installment="${esc(item.installment_number)}">${item.reserved ? "RETRY PAYMENT" : "PAY EMI NOW"}${ic("arrow-right", 13)}</button>`
                : "—";
              return [
                esc(`#${item.installment_number}`),
                fmtDate(item.due_date),
                money(item.principal_amount),
                money(item.interest_amount),
                money(item.late_payment_charges || 0),
                money(outstanding + Number(item.late_payment_charges || 0)),
                badge(status),
                payAction,
              ];
            });
            return `<section class="panel"><div class="panel-heading"><div><h2>Loan account ${esc(account.account_number)}</h2><p>${esc(account.customer_name || d.me.name)} · ${esc(account.vehicle || "Vehicle details unavailable")}</p></div></div>${facts([
              ["Outstanding principal", money(account.outstanding_principal)],
              ["Monthly EMI", money(account.emi_amount)],
              ["Loan status", account.status],
            ])}${table(
              ["EMI number", "Due date", "Principal", "Interest", "Late charges", "Total payable", "Status", ""],
              rows,
              "No EMI schedule is available for this account.",
            )}</section>`;
          });
          const historyRows = (S.customerEMIPayments || []).map((item) => {
            const status =
              item.status === "SETTLED"
                ? "SUCCESS"
                : item.status === "PENDING" &&
                    item.latest_attempt_status === "FAILED"
                  ? "PENDING · FAILED ATTEMPT"
                  : item.status;
            return [
              cell(item.transaction_id, item.account_number),
              esc(item.installment_number ? `#${item.installment_number}` : "—"),
              money(item.amount),
              fmtDate(item.payment_date || item.created_at),
              esc(item.razorpay_payment_id || "—"),
              badge(status),
              item.status === "SETTLED"
                ? `<button type="button" class="row-link" data-act="customer-emi-receipt" data-id="${esc(item.payment_id)}">Download receipt${ic("download", 12)}</button>`
                : "—",
            ];
          });
          return (
            `<section class="customer-emi-schedules"><div class="panel-heading"><div><h2>EMI Repayment Schedule</h2><p>Pay your own due or upcoming instalments securely through Razorpay TEST MODE.</p></div></div>${schedulePanels.join("") || `<section class="panel">${empty("No active loan account", "Your disbursed loan repayment schedule will appear here.")}</section>`}</section>` +
            `<section class="panel"><div class="panel-heading"><div><h2>EMI Payment History</h2><p>Verified Razorpay transactions and downloadable receipts.</p></div></div>${table(
              ["Transaction ID", "EMI number", "Amount", "Payment date", "Razorpay payment ID", "Status", ""],
              historyRows,
              "No LMS EMI payments have been made yet.",
            )}</section>`
          );
        })()
      : "";
  return (
    pageTitle(
      "EMI & payments",
      "Monitor repayments and download a receipt for each posted instalment.",
      actBtn("export-collections", "Export payments", "download"),
    ) +
    metrics([
      [
        "Total received",
        compact(total(d.payments, "amount")),
        d.payments.length + " successful payments",
      ],
      [
        "Principal",
        compact(total(d.payments, "principal")),
        "Principal repaid",
        "mint",
      ],
      [
        "Interest",
        compact(total(d.payments, "interest")),
        "Interest collected",
        "amber",
      ],
    ]) +
    `<section class="panel">${tabs(
      [
        ["Payment history", "Payment history", d.payments.length],
        ["Upcoming EMIs", "Upcoming EMIs", as.length],
      ],
      tab,
    )}${toolbar("Search payments or loan account…")}${
      tab === "Payment history"
        ? paged(
            [
              "Receipt",
              "Product / account",
              "Payment date",
              "Amount",
              "Status",
              "",
            ],
            ps.map((p) => [
              cell(p.id, p.method),
              cell(p.product, p.app),
              fmtDate(p.date),
              money(p.amount),
              badge(p.status),
              arrow("receipt", p.id, "Receipt"),
            ]),
          )
        : paged(
            ["Borrower", "Account", "Due date", "Instalment", "Status", ""],
            as
              .filter((a) => match(a.id + a.product + owner(a.owner)))
              .map((a, i) => [
                person(owner(a.owner), a.id, i),
                esc(a.product),
                fmtDate(a.due),
                money(
                  Math.min(
                    a.emi,
                    a.outstanding + Math.round((a.outstanding * a.rate) / 1200),
                  ),
                ),
                badge(iso(a.due) < iso() ? "Overdue" : "Upcoming"),
                arrow(
                  d.role === "Customer" ? "pay" : "schedule",
                  a.id,
                  d.role === "Customer" ? "Pay now" : "Schedule",
                ),
              ]),
          )
    }</section>` +
    customerEMIPanel
  );
}
function advanceEMIPaymentPage() {
  const demoPreview = isCustomerDemoPreview();
  const loans = S.advanceEMILoans || [];
  const account =
    loans.find((item) => item.account_number === S.advanceEMIAccount) ||
    loans[0];
  const history = S.advanceEMIHistory || [];
  if (!account)
    return (
      pageTitle(
        "Advance EMI payment",
        "Pay selected future installments from your actual LMS repayment schedule.",
      ) +
      `<section class="panel">${empty(
        "No eligible auto-loan account",
        "An active, disbursed loan account with upcoming installments will appear here.",
      )}</section>`
    );
  const schedule = S.advanceEMISchedule || [];
  const selected = new Set((S.advanceEMISelected || []).map(Number));
  const selectedRows = schedule.filter((item) =>
    selected.has(Number(item.installment_number)),
  );
  const totalAmount = selectedRows.reduce(
    (sum, item) => sum + Number(item.outstanding_amount || 0),
    0,
  );
  const selector = select(
    "account_number",
    loans.map((item) => [item.account_number, item.account_number]),
    account.account_number,
    `data-advance-account ${demoPreview ? "disabled" : ""}`,
  );
  const countOptions = [
    ["custom", "Custom selection"],
    ["1", "Pay next EMI"],
    ["2", "Pay 2 EMIs"],
    ["3", "Pay 3 EMIs"],
    ["6", "Pay 6 EMIs"],
  ];
  const rows = schedule.map((item) => [
    item.eligible
      ? `<input type="checkbox" aria-label="Select EMI ${esc(item.installment_number)}" data-advance-installment="${esc(item.installment_number)}" ${selected.has(Number(item.installment_number)) ? "checked" : ""} ${demoPreview ? "disabled" : ""}>`
      : "—",
    esc(`#${item.installment_number}`),
    fmtDate(item.due_date),
    money(item.emi_amount),
    money(item.paid_amount),
    money(item.outstanding_amount),
    badge(item.status.replaceAll("_", " ")),
  ]);
  const historyRows = history.map((item) => [
    cell(item.receipt_number || `Request ${item.payment_id}`, item.account_number),
    esc(
      item.installments
        .map((installment) => `#${installment.installment_number}`)
        .join(", ") || "—",
    ),
    money(item.amount),
    fmtDate(item.payment_date),
    badge(item.status.replaceAll("_", " ")),
    !demoPreview &&
      ["settled", "partially_refunded", "refunded", "reversed"].includes(
        item.status,
      )
      ? `<button class="row-link" data-act="advance-emi-receipt" data-id="${esc(item.payment_id)}">Receipt${ic("download", 12)}</button>`
      : demoPreview && item.receipt_number
        ? "Sample receipt"
        : "—",
  ]);
  return (
    pageTitle(
      "Advance EMI payment",
      demoPreview
        ? "Sample customer account and future installments for preview."
        : "Choose one or more future EMIs. Amounts come from your loan account's repayment schedule; no interest discount or principal prepayment is applied.",
    ) +
    (demoPreview
      ? note(
          "Demo data only. Payments and receipts are disabled in this preview.",
          "info",
          "warm",
        )
      : "") +
    `<section class="panel"><div class="panel-heading"><div><h2>Loan account</h2><p>${esc(account.vehicle_model || "Auto loan")} · ${esc(account.vehicle_registration_number || "Registration not listed")}</p></div>${selector}</div>${facts([
      ["Customer", account.customer_name],
      ["Loan account", account.account_number],
      ["Sanctioned amount", money(account.sanctioned_amount)],
      ["Outstanding principal", money(account.outstanding_principal)],
      ["Monthly EMI", money(account.emi_amount)],
      ["Next EMI due", fmtDate(account.next_emi_due_date)],
      ["EMIs paid", `${account.emis_paid} of ${account.total_emis}`],
      ["Advance EMI eligibility", account.advance_emi_eligible ? "Eligible" : "Not eligible"],
    ])}</section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>Select upcoming EMIs</h2><p>${demoPreview ? "Sample schedule; selection and payment are disabled." : "Original due dates are retained after verified payment."}</p></div>${select("advance_emi_count", countOptions, "custom", `data-advance-count aria-label="Select EMI count" ${demoPreview ? "disabled" : ""}`)}</div>${table(
      ["Select", "EMI", "Original due date", "EMI amount", "Already paid", "Amount payable", "Status"],
      rows,
      "No future installments are available for advance payment.",
    )}<div class="advance-payment-summary">${facts([
      ["Selected EMI count", selectedRows.length],
      [
        "Selected EMI numbers",
        selectedRows.map((item) => `#${item.installment_number}`).join(", ") || "—",
      ],
      [
        "Due dates",
        selectedRows.map((item) => fmtDate(item.due_date)).join(", ") || "—",
      ],
      ["EMI total", money(totalAmount)],
      ["Charges", money(0)],
      ["Total payable", money(totalAmount)],
    ])}${demoPreview ? `<button type="button" class="action-btn btn-navy" disabled>Demo only — payment disabled</button>` : `<button type="button" class="action-btn btn-navy" data-act="advance-emi-pay" ${selectedRows.length ? "" : "disabled"}>Confirm and pay${ic("arrow-right", 14)}</button>`}</div></section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>Advance EMI payment history</h2><p>Pending and completed transactions for your structured LMS accounts.</p></div></div>${table(
      ["Receipt / account", "Selected EMIs", "Amount", "Payment date", "Status", ""],
      historyRows,
      "No advance EMI payment requests yet.",
    )}</section>`
  );
}
function advanceEMIFinancePage() {
  const transactions = (S.financeAdvanceEMITransactions || []).filter((item) =>
    match(
      item.customer +
        item.account_number +
        item.receipt_number +
        item.gateway_reference +
        item.status,
    ),
  );
  const summary = S.financeAdvanceEMIReconciliation || {};
  return (
    pageTitle(
      "Advance EMI transactions",
      "Review verified collections, pending gateway orders, failures, refunds, and reversals by branch.",
    ) +
    metrics([
      [
        "Transactions",
        transactions.length,
        "Advance EMI payment records",
      ],
      [
        "Pending",
        summary.counts?.pending || 0,
        "Awaiting provider confirmation",
        "amber",
      ],
      [
        "Refunded",
        summary.counts?.refunded || 0,
        "Full refunds processed",
      ],
    ]) +
    table(
      ["Customer / receipt", "Account", "Installments", "Amount", "Status", "Date", "Method", "Gateway reference", ""],
      transactions.map((item) => [
        cell(item.customer, item.receipt_number || `Request ${item.payment_id}`),
        esc(item.account_number),
        esc(item.installment_numbers.map((number) => `#${number}`).join(", ")),
        money(item.amount),
        badge(item.status.replaceAll("_", " ")),
        fmtDate(item.payment_date),
        esc(item.method || "—"),
        esc(item.gateway_reference || "—"),
        item.receipt_number
          ? `<button class="row-link" data-act="advance-emi-receipt" data-id="${esc(item.payment_id)}">Receipt${ic("download", 12)}</button>`
          : "—",
      ]),
      "No advance EMI transactions are recorded.",
    )
  );
}
function advanceEMIAuditPage() {
  const rows = (S.advanceEMIAuditLogs || []).map((item) => [
    esc(item.event.replaceAll("_", " ")),
    esc(item.payment_id),
    esc(item.actor),
    fmtDate(item.timestamp),
    `<details><summary>View details</summary><pre>${esc(JSON.stringify(item.details, null, 2))}</pre></details>`,
  ]);
  return (
    pageTitle(
      "Advance EMI audit log",
      "Read-only history of payment initiation, provider confirmation, installment allocation, refund, and reversal events.",
    ) +
    table(
      ["Event", "Payment", "Actor", "Timestamp", "Details"],
      rows,
      "No advance EMI audit events are recorded.",
    )
  );
}
function customers() {
  const d = S.data,
    ps = d.profiles.filter(
      (p) => p.role === "Customer" && match(p.name + p.email + p.branch),
    );
  return (
    pageTitle(
      "Customer directory",
      "Contact details, financial profiles, and lending history.",
    ) +
    `<section class="panel">${toolbar("Search name, email, or branch…")}${paged(
      ["Customer", "Branch", "Employment", "KYC", "Applications", ""],
      ps.map((p, i) => [
        person(p.name, p.email, i),
        esc(p.branch),
        esc(p.employment),
        badge(p.kyc),
        String(d.applications.filter((a) => a.owner === p.id).length),
        arrow("customer", p.id, "View profile"),
      ]),
    )}</section>`
  );
}
function profile() {
  const d = S.data,
    p = d.me,
    picture = S.profilePictureUrl
      ? `<img src="${esc(S.profilePictureUrl)}" alt="${esc(p.name)} profile picture">`
      : esc(
          p.name
            .split(" ")
            .map((n) => n[0])
            .slice(0, 2)
            .join(""),
        );
  return (
    pageTitle(
      "My profile",
      "Manage your personal, contact, and employment information.",
    ) +
    `<div class="profile-layout"><section class="panel profile-card"><div class="profile-photo-preview">${picture}</div><h2>${esc(p.name)}</h2><p>${esc(p.email)}</p>${badge(d.role, "blue")}<form class="profile-picture-form" data-form="profile-picture"><label class="form-field"><span>Profile picture</span><input class="form-control" type="file" name="file" accept="image/jpeg,image/png,image/webp" required></label><p class="form-help">JPEG, PNG, or WebP; up to 3 MB.</p><div class="form-actions"><button class="action-btn btn-navy" type="submit">${ic("upload", 14)}${S.profilePictureUrl ? "Replace picture" : "Upload picture"}</button>${S.profilePictureUrl ? actBtn("profile-picture-remove", "Remove", "trash-2", "", "btn-lightline") : ""}</div></form>${facts(
      [
        ["KYC status", p.kyc],
        ["Email verification", p.verified ? "Verified" : "Not verified"],
        ["Mobile verification", p.mobileVerified ? "Verified" : "Not verified"],
        ["Branch", p.branch],
      ],
    )}${!p.verified ? actBtn("auth-otp", "Verify email", "mail") : ""}${d.smsEnabled && p.mobile && !p.mobileVerified ? actBtn("sms-start", "Verify mobile", "smartphone") : ""}</section><form class="panel padded" data-form="profile"><h2>Profile information</h2><p class="section-sub">Changes will be saved to your private account.</p><div class="form-columns">${field("Full name", inp("name", p.name, "text", 'required minlength="2" maxlength="80"'))}${field("Mobile number", inp("mobile", p.mobile, "tel", 'maxlength="24"'))}${field("Employment type", select("employment", ["Salaried", "Self-employed", "Business owner", "Retired"], p.employment))}${field("Employer / business", inp("employer", p.employer))}${field("Monthly income (₹)", inp("income", p.income, "number", 'required min="0"'))}${field("Monthly obligations (₹)", inp("obligations", p.obligations, "number", 'required min="0"'))}</div>${field("Residential address", textarea("address", p.address, 0, 2))}<div class="form-error" hidden></div><div class="form-actions"><button class="action-btn btn-navy" type="submit">${ic("check", 14)}Save changes</button></div></form></div>`
  );
}
const FAQ = [
  [
    "How are origination and servicing connected?",
    "Your application, approved terms, documents, and audit history share one reference. After sanction acceptance and a confirmed disbursement, your loan account and monthly EMI schedule become available.",
  ],
  [
    "Which documents should I upload?",
    "Prepare identity and address proof, income records, salary slips, and bank statements. Home loans also use property documents; credit card loans use card statements. Your reviewer may request further evidence.",
  ],
  [
    "Where can I see my payment receipts?",
    "Open EMI & payments, select a posted transaction, and download its PDF receipt. Loan statements can be exported in PDF or Excel.",
  ],
  [
    "Who can make the final credit decision?",
    "Loan officers review and recommend. Credit managers and authorized administrators approve, reject, or return a forwarded application. Finance staff cannot change credit decisions.",
  ],
  [
    "Does a demo payment move money?",
    "No. Demo payments update only the sample ledger. Private accounts need configured hosted checkout or a bank credit verified by authorized finance staff.",
  ],
];
function support() {
  const d = S.data;
  return (
    pageTitle(
      "Support center",
      "Get assistance with applications, documents, accounts, and repayments.",
      actBtn("ticket-new", "Raise a request", "plus", "", "btn-navy"),
    ) +
    `<section class="panel"><div class="panel-heading"><h2>Support requests</h2><span class="tiny-tag">${d.tickets.length} requests</span></div>${paged(
      ["Request", "Category", "Opened", "Status", ""],
      d.tickets
        .filter((t) => match(t.subject + t.id))
        .map((t) => [
          cell(t.subject, t.id),
          esc(t.category),
          fmtDate(t.date),
          badge(t.status),
          arrow("ticket", t.id, "Open"),
        ]),
      "No support requests yet",
    )}</section><section class="panel faq-panel"><div class="panel-heading"><h2>Frequently asked questions</h2></div>${FAQ.map(([q, a]) => `<details><summary>${esc(q)}${ic("chevron-down", 15)}</summary><p>${esc(a)}</p></details>`).join("")}</section>`
  );
}
function notices() {
  return (
    pageTitle(
      "Notifications",
      "Application milestones, upcoming payments, and workspace updates.",
      actBtn("read-notices", "Mark all read", "check-check"),
    ) +
    `<section class="panel">${S.data.notices.length ? S.data.notices.map((n) => `<button class="notification-row ${n.read ? "" : "unread"}" data-nav="${esc(mapPage(n.page))}">${pillIcon("bell", "blue")}<span><strong>${esc(n.title)}</strong><p>${esc(n.text)}</p><small>${fmtDate(n.date)}</small></span>${ic("chevron-right", 14)}</button>`).join("") : empty("You’re all caught up")}</section>`
  );
}
export const mapPage = (s) =>
  ({
    "My applications": "Applications",
    "EMI & payments": "Payments",
    "Advance EMI Payment": "Advance EMI Payment",
    "My loans": "Loan accounts",
    "Support center": "Support center",
  })[s] || s;
function admin() {
  const d = S.data,
    tab = S.tab || "People",
    adminTabs = ["People", "Role permissions", "Policy & pricing", "Branches"];
  if (
    d.demoDisbursementPaymentsEnabled &&
    d.capabilities.includes("users.manage")
  )
    adminTabs.push("Demo Central Account");
  const add =
    tab === "People"
      ? actBtn("user-edit", "Add user", "user-round-plus", "", "btn-navy")
      : tab === "Branches"
        ? actBtn("branch-new", "Add branch", "plus", "", "btn-navy")
        : tab === "Policy & pricing"
          ? actBtn("proposal", "Propose change", "plus", "", "btn-navy")
          : tab === "Role permissions" &&
              d.capabilities.includes("roles.manage")
            ? actBtn("new-role", "Create custom role", "plus", "", "btn-navy")
            : tab === "Demo Central Account" &&
                d.capabilities.includes("users.manage")
              ? actBtn("demo-central-account-new", "Add demo account", "plus", "", "btn-navy")
            : "";
  let body = "";
  if (tab === "People") {
    const users = d.profiles.filter((p) =>
      match(p.name + p.email + p.role + p.branch),
    );
    body =
      toolbar("Search users, role, or branch…") +
      paged(
        ["User", "Role", "Branch", "Status", ""],
        users.map((p, i) => [
          person(p.name, p.email, i),
          esc(p.role),
          esc(p.branch),
          badge(p.active ? "Active" : "Inactive"),
          arrow("user-edit", p.id, "Manage"),
        ]),
      );
  } else if (tab === "Role permissions") {
    body = `<div class="permission-grid">${Object.entries({
      ...d.permissions,
      ...Object.fromEntries(
        (d.roleDefinitions || []).map((r) => [r.name, r.permissions]),
      ),
    })
      .map(
        ([role, actions]) =>
          `<section><div>${pillIcon(role === "Administrator" ? "shield-check" : "user-round", "blue")}<h3>${esc(role)}</h3></div><p>${actions.map((a) => `<span class="permission-tag">${ic("check", 11)}${esc(a)}</span>`).join("")}</p></section>`,
      )
      .join("")}</div>`;
  } else if (tab === "Branches") {
    const branches = [
      ...new Set([
        ...d.profiles.map((p) => p.branch),
        ...(d.branches || []).map((b) => b.name),
      ]),
    ];
    body = paged(
      ["Branch", "Department", "Staff", "Customers", "Active accounts"],
      branches.map((b) => {
        const us = d.profiles.filter((p) => p.branch === b),
          ids = new Set(us.map((p) => p.id));
        return [
          cell(
            b,
            (d.branches || []).find((x) => x.name === b)?.code ||
              "Operational branch",
          ),
          esc(
            (d.branches || []).find((x) => x.name === b)?.department ||
              "Lending",
          ),
          us.filter((p) => p.role !== "Customer").length,
          us.filter((p) => p.role === "Customer").length,
          d.applications.filter(
            (a) => ids.has(a.owner) && a.stage === "Disbursed",
          ).length,
        ];
      }),
    );
  } else if (
    tab === "Demo Central Account" &&
    d.demoDisbursementPaymentsEnabled
  ) {
    const accounts = S.financeDemoCentralAccounts || [];
    body =
      note(
        "DEMO ONLY. These fictional, encrypted Head Office accounts and balances exist only in the demo ledger. No bank network is contacted and no real funds can be transferred.",
        "shield-check",
        "warm",
      ) +
      `<div class="padded">${accounts.length
        ? accounts
            .map(
              (account) =>
                `<section class="panel padded"><div class="line-heading"><h3>${esc(account.account_reference)} · ${esc(account.account_holder_name)}</h3>${badge(account.is_active ? "Active" : "Inactive", account.is_active ? "green" : "amber")}</div>${facts([
                  ["Institution", account.bank_name],
                  ["Branch", account.branch_name],
                  ["Account", account.masked_account_number],
                  ["IFSC", account.ifsc_code],
                  ["Opening demo balance", money(account.opening_demo_balance)],
                  ["Available demo balance", money(account.available_demo_balance)],
                  ["NEFT charge", money(account.neft_charge)],
                  ["RTGS charge / minimum", money(account.rtgs_charge) + " / " + money(account.rtgs_minimum)],
                  ["Maker-checker", account.maker_checker_enabled ? "Enabled" : "Disabled"],
                ])}${account.ledger_entries?.length
                  ? table(
                      ["Demo UTR", "Rail", "Debit", "Balance after", "Date"],
                      account.ledger_entries.map((entry) => [
                        esc(entry.transaction_reference),
                        badge(entry.payment_mode, "blue"),
                        money(entry.amount),
                        money(entry.balance_after),
                        fmtDate(entry.created_at, true),
                      ]),
                      "No demo ledger entries",
                    )
                  : note("No demo ledger entries yet.", "landmark")}${actBtn("demo-central-account-edit", "Configure", "pencil", account.id, "btn-navy")}</section>`,
            )
            .join("")
        : empty("No demo central accounts are configured.")}${actBtn("demo-central-account-new", "Add demo account", "plus", "", "btn-navy")}</div>`;
  } else {
    body = policyBody();
  }
  return (
    pageTitle(
      "Administration",
      "Manage institutional access, lending rules, and branch operations.",
      add,
    ) +
    `<section class="panel">${tabs(
      adminTabs.map((t) => [t, t]),
      tab,
    )}${body}</section><div class="workspace-shortcuts">${navBtn("Loan products", "Configure loan products")}${navBtn("Audit log", "Review audit log")}${navBtn("Disbursements", "Finance operations")}</div>`
  );
}
export function policyBody() {
  const d = S.data,
    p = d.policy;
  return `<div class="padded"><div class="line-heading"><h3>Active credit policy</h3>${badge("Version " + p.version, "blue")}</div>${facts(
    [
      ["Minimum credit score", p.minScore],
      ["Minimum monthly income", money(p.minIncome)],
      ["Maximum debt-to-income", p.maxDti + "%"],
      ["Maximum loan-to-value", p.maxLtv + "%"],
    ],
  )}${note("Changes require a different authorized reviewer and take effect on the approved date. Existing loan terms are unchanged.", "shield-check")}</div><div class="panel-heading"><h2>Change requests</h2></div>${paged(
    ["Proposal", "Change", "Effective date", "Submitted by", "Status", ""],
    (d.governance || []).map((g) => [
      cell(g.label, g.id),
      esc(g.kind),
      fmtDate(g.effectiveOn),
      esc(g.makerName),
      badge(g.state),
      arrow("proposal-review", g.id, "Review"),
    ]),
    "No policy changes proposed",
  )}`;
}
function reports() {
  const d = S.data,
    kind = S.activeReport || "applications";
  const kinds =
    d.role === "Finance Manager"
      ? [
          ["collections", "EMI collections"],
          ["portfolio", "Active portfolio"],
        ]
      : [
          ["applications", "Application register"],
          ["risk", "Credit risk assessment"],
          ["portfolio", "Active portfolio"],
          ["documents", "Document verification"],
          ["collections", "EMI collections"],
          ...(d.role === "Administrator" ? [["audit", "Audit activity"]] : []),
        ];
  if (!kinds.some(([k]) => k === kind)) S.activeReport = kinds[0][0];
  const branches = [
    "All branches",
    ...new Set(d.profiles.map((p) => p.branch)),
  ];
  const docs = kind === "documents",
    ps = kind === "collections";
  const now = iso(),
    start = S.reportFrom || "2000-01-01",
    end = S.reportTo || now,
    branch = S.reportBranch;
  const xs = (
    ps
      ? d.payments
      : docs
        ? d.documents
        : kind === "audit"
          ? d.audit
          : d.applications
  ).filter(
    (a) =>
      a.date.slice(0, 10) >= start &&
      a.date.slice(0, 10) <= end &&
      (branch === "All branches" ||
        d.profiles.find((p) => p.id === a.owner)?.branch === branch) &&
      (kind !== "portfolio" || ["Disbursed", "Repaid"].includes(a.stage)),
  );
  return (
    pageTitle(
      "Reports & analytics",
      "Build a filtered report and export a point-in-time portfolio snapshot.",
    ) +
    `<section class="panel padded"><div class="line-heading"><h2>Report builder</h2>${pillIcon("sliders-horizontal", "blue", 16)}</div><div class="report-fields">${field("Report type", select("kind", kinds, S.activeReport, 'data-setting="activeReport"'))}${field("From date", inp("from", S.reportFrom, "date", 'data-setting="reportFrom"'))}${field("To date", inp("to", S.reportTo, "date", 'data-setting="reportTo" max="' + now + '"'))}${field("Branch", select("branch", branches, S.reportBranch, 'data-setting="reportBranch"'))}</div></section><section class="panel"><div class="panel-heading"><div><h2>${esc(kinds.find(([k]) => k === S.activeReport)?.[1] || "Report")}</h2><p>${xs.length} matching records</p></div><div class="button-row">${actBtn("report-xlsx", "Excel", "file-spreadsheet")}${actBtn("report-pdf", "PDF", "download", "", "btn-navy")}</div></div>${
      ps
        ? paged(
            ["Receipt", "Account", "Amount", "Principal", "Interest", "Date"],
            xs.map((p) => [
              p.id,
              p.app,
              money(p.amount),
              money(p.principal),
              money(p.interest),
              fmtDate(p.date),
            ]),
          )
        : docs
          ? paged(
              ["Document", "Reference", "Type", "Verification"],
              xs.map((p) => [
                esc(p.name),
                esc(p.app),
                esc(p.category),
                badge(p.status),
              ]),
            )
          : kind === "audit"
            ? paged(
                ["Actor", "Event", "Reference", "Date"],
                xs.map((p) => [
                  esc(p.actor),
                  esc(p.action),
                  esc(p.target),
                  fmtDate(p.date),
                ]),
              )
            : paged(
                [
                  "Reference",
                  "Product",
                  kind === "risk" ? "Risk" : "Principal",
                  "Status",
                  "Submitted",
                ],
                xs.map((a) => [
                  esc(a.id),
                  esc(a.product),
                  kind === "risk"
                    ? badge(a.assessment?.risk || "—")
                    : money(kind === "portfolio" ? a.outstanding : a.amount),
                  badge(a.stage),
                  fmtDate(a.date),
                ]),
              )
    }</section>`
  );
}
function auditLog() {
  const d = S.data,
    rows = (S.accessEvents || d.audit).filter((a) =>
      match(a.actor + a.action + a.target + a.detail),
    );
  return (
    pageTitle(
      "Audit log",
      "Trace lending decisions, financial postings, configuration changes, and sign-ins.",
      d.role === "Administrator"
        ? actBtn("audit-export", "Export audit", "download")
        : "",
    ) +
    `<section class="panel">${toolbar("Search event, actor, or reference…")}${paged(
      ["Event / remarks", "Actor", "Reference", "Timestamp"],
      rows.map((a) => [
        cell(a.action, a.detail),
        cell(a.actor, a.role),
        esc(a.target || "Workspace"),
        fmtDate(a.date) +
          " " +
          new Date(a.date).toLocaleTimeString("en-GB", {
            hour: "2-digit",
            minute: "2-digit",
          }),
      ]),
    )}</section>`
  );
}
function statements() {
  const d = S.data,
    loans = d.applications.filter((a) =>
      ["Disbursed", "Repaid"].includes(a.stage),
    ),
    a = loans.find((a) => a.id === S.statementLoan) || loans[0];
  if (!a)
    return (
      pageTitle("Loan statements", "Your consolidated repayment records.") +
      `<section class="panel">${empty("No loan statements yet", "Statements are available after loan disbursement.")}</section>`
    );
  S.statementLoan = a.id;
  const ps = d.payments.filter(
    (p) =>
      p.app === a.id &&
      p.date.slice(0, 10) >= (S.reportFrom || "2000-01-01") &&
      p.date.slice(0, 10) <= (S.reportTo || iso()),
  );
  return (
    pageTitle(
      "Loan statements",
      "Download an account-specific summary of principal and interest payments.",
      actBtn(
        "statement-pdf",
        "Download statement",
        "download",
        a.id,
        "btn-navy",
      ),
    ) +
    `<section class="panel padded"><div class="report-fields statement-filter">${field(
      "Loan account",
      select(
        "account",
        loans.map((a) => [a.id, a.product + " · " + a.id]),
        a.id,
        'data-setting="statementLoan"',
      ),
    )}${field("From", inp("from", S.reportFrom, "date", 'data-setting="reportFrom"'))}${field("To", inp("to", S.reportTo, "date", 'data-setting="reportTo"'))}</div></section><section class="panel"><div class="statement-head"><small class="eyebrow">ACCOUNT STATEMENT</small><h2>${esc(a.product)}</h2><p>${esc(owner(a.owner))} · ${esc(a.id)}</p></div>${metrics(
      [
        [
          "Payments in period",
          money(total(ps, "amount")),
          "Recorded instalments",
        ],
        [
          "Principal repaid",
          money(total(ps, "principal")),
          "In selected period",
          "mint",
        ],
        [
          "Interest paid",
          money(total(ps, "interest")),
          "In selected period",
          "amber",
        ],
      ],
    )}<div class="panel-heading"><h2>Repayment activity</h2>${actBtn("statement-excel", "Excel", "file-spreadsheet", a.id)}</div>${paged(
      ["Date", "Receipt", "Principal", "Interest", "Total"],
      ps.map((p) => [
        fmtDate(p.date),
        esc(p.id),
        money(p.principal),
        money(p.interest),
        money(p.amount),
      ]),
    )}</section>`
  );
}
function financeDesk() {
  const d = S.data,
    f = d.finance || { entries: [], disbursements: [], events: [] };
  const dis = S.page === "Disbursements",
    rec = S.page === "Reconciliation",
    tab =
      S.tab || (dis ? "Ready to post" : rec ? "Bank entries" : "Loan accounts"),
    as = d.applications
      .filter((a) => (dis ? a.stage === "Accepted" : a.stage === "Disbursed"))
      .filter((a) => match(a.id + a.product + owner(a.owner)))
      .sort((a, b) => a.due.localeCompare(b.due));
  let rows, cols;
  if (dis && tab === "Posted register") {
    cols = [
      "Posting",
      "Bank reference",
      "Amount",
      "Transfer date",
      "Recorded by",
    ];
    rows = f.disbursements
      .filter((r) => match(r.loan + r.reference))
      .map((r) => [
        cell(r.id, r.loan),
        esc(r.reference),
        money(r.amount),
        fmtDate(r.settledOn),
        esc(r.actor),
      ]);
  } else if (rec) {
    cols = [
      "Bank reference",
      "Receipt",
      "Gross amount",
      "Settlement date",
      "Status",
      "",
    ];
    rows = f.entries
      .filter((e) => match(e.reference + e.receipt))
      .map((e) => [
        cell(e.reference, e.source),
        esc(e.receipt || "Not linked"),
        money(e.amount),
        fmtDate(e.settledOn),
        badge(e.status),
        arrow("bank-review", e.id, "Review"),
      ]);
  } else if (!dis && tab === "Follow-ups") {
    cols = ["Loan account", "Follow-up date", "Note", "Status", ""];
    rows = f.events
      .filter((e) => e.type === "Follow-up")
      .map((e) => [
        esc(e.loan),
        fmtDate(e.followUpOn),
        esc(e.note),
        badge(e.closedAt ? "Completed" : "Open"),
        e.closedAt ? "—" : arrow("finish-followup", e.id, "Complete"),
      ]);
  } else if (dis && tab === "Dealer Disbursement History") {
    cols = [
      "Loan Application",
      "Customer",
      "Dealer",
      "Bank",
      "Masked Account",
      "IFSC",
      "Invoice",
      "Amount",
      "Transaction",
      "Payment Date",
      "Status",
    ];
    rows = (S.dealerDisbursementHistory || [])
      .filter((item) => match(
        item.loan_application_id + item.customer_name + item.dealer_name +
        item.invoice_number + item.transaction_reference,
      ))
      .map((item) => [
        esc(item.loan_application_id),
        esc(item.customer_name),
        esc(item.dealer_name),
        esc(item.bank_name),
        esc(item.masked_account_number),
        esc(item.ifsc_code),
        esc(item.invoice_number),
        money(item.disbursement_amount),
        esc(item.transaction_reference || "Pending"),
        fmtDate(item.payment_date, true),
        badge(item.payment_status.replaceAll("_", " ")),
      ]);
  } else if (dis) {
    const ready = S.financeDisbursements || [];
    cols = [
      "Borrower / application",
      "Branch",
      "Approved amount",
      "Finance status",
      "",
    ];
    rows = ready
      .filter((item) =>
        match(item.application_reference + item.customer + item.branch),
      )
      .map((item, index) => [
        person(item.customer || owner(item.owner), item.application_reference, index),
        esc(item.branch || "Branch not assigned"),
        money(item.approved_amount),
        badge(item.status.replaceAll("_", " ")),
        arrow(
          "finance-disbursement-ready",
          item.application_reference,
          item.case?.status === "approved" || item.case?.status === "processing"
            ? "Execute Demo NEFT / RTGS"
            : item.case
              ? "Review status"
              : "Verify & send",
        ),
      ]);
  } else {
    cols = [
      "Borrower",
      "Loan product",
      dis ? "Accepted principal" : "EMI due",
      dis ? "Term" : "Due date",
      "Status",
      "",
    ];
    rows = as.map((a, i) => [
      person(owner(a.owner), a.id, i),
      esc(a.product),
      money(dis ? a.recommended || a.amount : a.emi),
      dis ? a.tenure + " months" : fmtDate(a.due),
      badge(dis ? "Accepted" : iso(a.due) < iso() ? "Overdue" : "Upcoming"),
      arrow(
        dis ? "disburse" : "collect",
        a.id,
        dis ? "Post transfer" : "Manage",
      ),
    ]);
  }
  return (
    pageTitle(
      S.page,
      dis
        ? "Verify financial terms and send accepted sanctions to the assigned Branch Manager."
        : rec
          ? "Match bank credits to existing receipts; differences stay in review."
          : "Manage due instalments, confirmed bank credits, and customer follow-ups.",
      rec
        ? actBtn("bank-import", "Import bank entries", "upload", "", "btn-navy")
        : dis
          ? ""
          : actBtn("reminders", "Run reminders", "bell", "", "btn-navy"),
    ) +
    metrics(
      dis
        ? [
            [
              "Accepted applications",
              (S.financeDisbursements || []).length,
              "Finance readiness queue",
            ],
            [
              "Recorded transfers",
              f.disbursements.length,
              "Sandbox or verified records",
              "mint",
            ],
            [
              "Disbursed principal",
              compact(total(f.disbursements, "amount")),
              "Recorded transfers",
              "amber",
            ],
          ]
        : rec
          ? [
              ["Bank credits", f.entries.length, "Imported records"],
              [
                "Matched",
                f.entries.filter((e) => e.status === "Matched").length,
                "Verified settlements",
                "mint",
              ],
              [
                "To review",
                f.entries.filter((e) =>
                  ["Unmatched", "Exception"].includes(e.status),
                ).length,
                "Unresolved credits",
                "amber",
              ],
            ]
          : [
              ["Active accounts", as.length, "Currently servicing"],
              [
                "Overdue accounts",
                as.filter((a) => iso(a.due) < iso()).length,
                "Past their due date",
                "amber",
              ],
              [
                "Collections",
                compact(total(d.payments, "amount")),
                "Recorded receipts",
                "mint",
              ],
            ],
    ) +
    `<section class="panel">${
      !rec
        ? tabs(
            (dis
              ? ["Ready to post", "Posted register", "Dealer Disbursement History"]
              : ["Loan accounts", "Follow-ups"]
            ).map((t) => [t, t]),
            tab,
          )
        : ""
    }${toolbar("Search loan or bank reference…")}${paged(cols, rows)}</section>`
  );
}
function financeDemoPaymentDesk() {
  const pending = S.financeDemoDisbursements || [];
  const payments = S.financeDemoPayments || [];
  const historyRows = S.financeDemoHistory || [];
  const filters = S.financeDemoFilters || {};
  const metricsData = S.financeDemoMetrics || {};
  const activeSource = (S.financeDemoCentralAccounts || []).find(
    (account) => account.is_active,
  );
  const sectionNames = [
    "Pending Disbursements",
    "Dealer Bank Details",
    "Beneficiary Verification",
    "Payment Processing",
    "Successful Payments",
    "Failed Payments",
    "NEFT / RTGS Analytics",
    "Disbursement History",
    "Payment Receipts",
  ];
  const tab = sectionNames.includes(S.tab) ? S.tab : sectionNames[0];
  const filtered = payments.filter((payment) => {
    if (filters.status && payment.status !== filters.status) return false;
    if (
      filters.dealer &&
      !payment.dealer_name.toLowerCase().includes(filters.dealer.toLowerCase())
    )
      return false;
    if (filters.date_from && iso(payment.payment_date) < filters.date_from)
      return false;
    if (filters.date_to && iso(payment.payment_date) > filters.date_to)
      return false;
    return match(
      payment.application_reference +
        payment.customer_name +
        payment.dealer_name +
        payment.transaction_reference,
    );
  });
  const eligible = pending.filter((item) =>
    ["approved", "failed", "demo_failed"].includes(item.case_status),
  );
  let headings = [];
  let rows = [];
  if (tab === "Pending Disbursements") {
    headings = [
      "Application Number",
      "Customer / ID",
      "Mobile",
      "Vehicle",
      "Dealer",
      "Approved Amount",
      "Rate / Tenure",
      "Credit Approval",
      "Finance Status",
      "",
    ];
    rows = eligible
      .filter((item) =>
        match(
          item.application_reference +
            item.customer_name +
            item.customer_id +
            item.dealer_name,
        ),
      )
      .map((item) => [
        cell(item.application_reference, item.branch),
        cell(item.customer_name, item.customer_id),
        esc(item.mobile || "—"),
        esc(item.vehicle_model || "—"),
        esc(item.dealer_name || "—"),
        money(item.final_sanctioned_amount),
        esc(item.interest_rate + "% · " + item.tenure_months + " months"),
        fmtDate(item.credit_approval_date, true),
        badge(item.case_status.replaceAll("_", " ")),
        arrow(
          "demo-disbursement-process",
          item.id,
          ["failed", "demo_failed"].includes(item.case_status)
            ? "Retry payment"
            : "Process payment",
        ),
      ]);
  } else if (tab === "Dealer Bank Details" || tab === "Beneficiary Verification") {
    const withBeneficiary = pending.filter((item) => item.beneficiary);
    const selected =
      tab === "Beneficiary Verification"
        ? withBeneficiary.filter(
            (item) =>
              item.beneficiary.verification_status !== "demo_verified",
          )
        : withBeneficiary;
    headings = [
      "Application",
      "Dealer",
      "Beneficiary",
      "Bank",
      "Masked Account",
      "IFSC",
      "Verification",
      "",
    ];
    rows = selected.map((item) => [
      esc(item.application_reference),
      esc(item.dealer_name),
      esc(item.beneficiary.account_holder_name),
      esc(item.beneficiary.bank_name),
      esc(item.beneficiary.masked_account_number),
      esc(item.beneficiary.ifsc_code),
      badge(item.beneficiary.verification_status.replaceAll("_", " ")),
      arrow("demo-disbursement-process", item.id, "Review"),
    ]);
  } else if (tab === "Payment Processing") {
    const list = filtered.filter(
      (payment) =>
        payment.status === "pending" ||
        payment.status === "awaiting_approval",
    );
    headings = [
      "Transaction",
      "Application",
      "Dealer",
      "Amount",
      "Date",
      "Mode",
      "Status",
      "",
    ];
    rows = list.map((payment) => [
      esc(payment.transaction_reference),
      esc(payment.application_reference),
      esc(payment.dealer_name),
      money(payment.payment_amount),
      fmtDate(payment.payment_date, true),
      badge(payment.payment_mode, "amber"),
      badge(payment.status),
      payment.status === "awaiting_approval"
        ? actBtn("demo-payment-approve", "Authorize", "badge-check", payment.id, "btn-navy")
        : actBtn("demo-payment-refresh", "Refresh status", "refresh-cw", payment.id),
    ]);
  } else if (tab === "Successful Payments" || tab === "Failed Payments") {
    const target = tab === "Successful Payments" ? "successful" : "failed";
    const list = filtered.filter((payment) => payment.status === target);
    headings = [
      "Transaction",
      "Application",
      "Customer",
      "Dealer",
      "Amount",
      "Date",
      "Status",
      "",
    ];
    rows = list.map((payment) => [
      esc(payment.transaction_reference),
      esc(payment.application_reference),
      esc(payment.customer_name),
      esc(payment.dealer_name),
      money(payment.payment_amount),
      fmtDate(payment.payment_date, true),
      badge(payment.status),
      payment.status === "successful"
        ? actBtn("demo-payment-receipt", "Receipt", "download", payment.id)
        : actBtn("demo-payment-retry", "Retry", "rotate-ccw", payment.id),
    ]);
  } else if (tab === "NEFT / RTGS Analytics") {
    headings = ["Payment Rail", "Successful Payments", "Failed Payments", "Successful Amount", "Status"];
    rows = ["NEFT", "RTGS"].map((rail) => [
      badge(rail, "blue"),
      metricsData[rail.toLowerCase() + "_successful"] || 0,
      metricsData[rail.toLowerCase() + "_failed"] || 0,
      money(metricsData[rail.toLowerCase() + "_amount"] || 0),
      "DEMO SIMULATED ONLY",
    ]);
  } else if (tab === "Disbursement History") {
    headings = [
      "Application",
      "Branch",
      "Action",
      "Reference",
      "Processed by",
      "Date",
      "Details",
    ];
    rows = historyRows.map((entry) => [
      esc(entry.application_reference),
      esc(entry.branch),
      badge(entry.action.replaceAll("_", " ")),
      esc(entry.reference || "—"),
      esc(entry.actor_name || entry.actor),
      fmtDate(entry.created_at, true),
      esc(entry.remarks || "—"),
    ]);
  } else {
    const list = filtered.filter((payment) => payment.receipt_available);
    headings = [
      "Receipt",
      "Transaction",
      "Application",
      "Customer",
      "Amount",
      "Date",
      "",
    ];
    rows = list.map((payment) => [
      esc(payment.receipt_number),
      esc(payment.transaction_reference),
      esc(payment.application_reference),
      esc(payment.customer_name),
      money(payment.payment_amount),
      fmtDate(payment.payment_date, true),
      actBtn("demo-payment-receipt", "Payment Advice", "file-down", payment.id),
    ]);
  }
  const showFilters = [
    "Payment Processing",
    "Successful Payments",
    "Failed Payments",
    "Payment Receipts",
  ].includes(tab);
  return (
    pageTitle(
      "Loan Disbursement Payment",
      "Process Branch-approved loans using sample beneficiary details and an isolated simulator. No real bank transfer is possible.",
      badge("DEMO / SANDBOX ONLY", "amber"),
    ) +
      note(
        "All beneficiary accounts must use SAMPLE data. Simulated payments never call a bank, create a production ledger entry, or activate a real LMS loan account.",
        "shield-check",
      ) +
      (activeSource
        ? note(
            `${activeSource.account_reference} · ${activeSource.masked_account_number} · available demo balance ${money(activeSource.available_demo_balance)} · NEFT ${money(activeSource.neft_charge)} · RTGS ${money(activeSource.rtgs_charge)} · RTGS minimum ${money(activeSource.rtgs_minimum)}`,
            "landmark",
            "warm",
          )
        : note(
            "No active demo Head Office account is configured. Ask an Administrator to configure it before payment processing.",
            "circle-alert",
            "warm",
          )) +
      metrics([
        ["Pending Disbursements", eligible.length, "Assigned branch only"],
        [
          "Demo Payments Processed",
          metricsData.processed || 0,
          "Recorded attempts",
        ],
        [
          "Successful Demo Payments",
          metricsData.successful || 0,
          "Simulated success",
        ],
        ["Failed Demo Payments", metricsData.failed || 0, "Retry is auditable"],
        [
          "Pending Demo Transactions",
          (metricsData.pending || 0) +
            (metricsData.awaiting_approval || 0),
          "Awaiting simulator / checker",
        ],
        [
          "Total Demo Amount",
          compact(metricsData.amount || 0),
          "Successful demo payments",
        ],
      ]) +
      `<section class="panel">${tabs(
        sectionNames.map((name) => {
          const count = {
            "Pending Disbursements": eligible.length,
            "Dealer Bank Details": pending.filter((item) => item.beneficiary)
              .length,
            "Beneficiary Verification": pending.filter(
              (item) =>
                item.beneficiary &&
                item.beneficiary.verification_status !== "demo_verified",
            ).length,
            "Payment Processing":
              (metricsData.pending || 0) +
              (metricsData.awaiting_approval || 0),
            "Successful Payments": metricsData.successful || 0,
            "Failed Payments": metricsData.failed || 0,
            "Disbursement History": historyRows.length,
            "Payment Receipts": payments.filter(
              (item) => item.receipt_available,
            ).length,
            "NEFT / RTGS Analytics": 2,
          }[name];
          return [name, name, count];
        }),
        tab,
      )}${
        showFilters
          ? `<form data-form="demo-payment-filters" class="list-toolbar"><label class="form-field"><span>From</span>${inp("date_from", filters.date_from, "date")}</label><label class="form-field"><span>To</span>${inp("date_to", filters.date_to, "date")}</label><label class="form-field"><span>Branch</span>${inp("branch", S.data.me.branch, "text", "readonly")}</label><label class="form-field"><span>Dealer</span>${inp("dealer", filters.dealer)}</label><label class="form-field"><span>Status</span>${select("status", [["", "All statuses"], ["successful", "Successful"], ["failed", "Failed"], ["pending", "Pending"], ["awaiting_approval", "Awaiting checker"]], filters.status)}</label><button class="action-btn btn-navy" type="submit">Apply filters${ic("filter", 14)}</button></form>`
          : ""
      }${table(headings, rows, `No ${tab.toLowerCase()} to display`)}</section>`
  );
}
export function calculator() {
  return (
    pageTitle(
      "EMI calculator",
      "Estimate a monthly instalment and compare principal with total interest.",
    ) +
    `<div class="calculator-grid"><section class="panel padded"><div class="line-heading"><h2>Loan parameters</h2>${pillIcon("calculator", "blue")}</div>${[
      ["Loan amount (₹)", "calc-amount", 2500000, 10000, 50000000, 10000],
      ["Annual interest rate (%)", "calc-rate", 8.5, 0.1, 48, 0.05],
      ["Tenure (months)", "calc-term", 180, 1, 360, 1],
    ]
      .map(
        ([l, n, v, min, max, step]) =>
          `<div class="calc-row">${field(l, inp(n, v, "number", `id="${n}" min="${min}" max="${max}" step="${step}" data-calc="${n}"`))}<input type="range" class="form-range" aria-label="${l} slider" min="${min}" max="${max}" step="${step}" value="${v}" data-slider="${n}"><div><small>${Number(min).toLocaleString("en-IN")}</small><small>${Number(max).toLocaleString("en-IN")}</small></div></div>`,
      )
      .join(
        "",
      )}${note("This estimate uses monthly reducing-balance interest. Final terms are set in your sanction letter.", "info")}</section><section class="panel calculator-output"><span class="eyebrow">ESTIMATED MONTHLY EMI</span><h2 id="estimate-emi"></h2><div id="estimate-ring" class="ring-chart"><span><small>Loan tenure</small><strong id="estimate-months"></strong></span></div><div id="estimate-facts"></div></section></div>`
  );
}
export function updateCalculator() {
  if (!$("#estimate-emi")) return;
  const a = Number($("#calc-amount").value),
    r = Number($("#calc-rate").value),
    t = Number($("#calc-term").value),
    monthly = emi(a, r, t),
    all = monthly * t;
  $("#estimate-emi").textContent = money(monthly);
  $("#estimate-months").textContent = t + " months";
  $("#estimate-ring").style.setProperty(
    "--portion",
    Math.min(100, (100 * a) / (all || 1)) + "%",
  );
  $("#estimate-facts").innerHTML = facts([
    ["Loan principal", money(a)],
    ["Total interest", money(Math.max(0, all - a))],
    ["Total repayment", money(all)],
  ]);
}
function collectionPortal() {
  const dashboard = S.collectionDashboard || { metrics: {}, dpd_buckets: {} };
  const m = dashboard.metrics || {};
  if (S.page === "Customer Management") {
    return pageTitle("Customer collection management", "Search existing loan accounts and review outstanding repayment positions.") +
      toolbar("Search account or application reference…") +
      table(
        ["Loan account", "Outstanding principal", "EMI", "Due date", "Overdue", "DPD", "Officer"],
        S.collectionCustomers.filter((r) => match(r.account_number + r.application_reference)).map((r) => [
          cell(r.account_number, r.application_reference),
          money(r.outstanding_principal),
          money(r.emi_amount),
          r.emi_due_date ? fmtDate(r.emi_due_date) : "—",
          money(r.overdue_amount),
          `${r.dpd} · ${esc(r.dpd_bucket)}`,
          esc(r.collection_officer || "Unassigned"),
        ]),
        "No collection accounts found",
      );
  }
  if (S.page === "EMI Collections") {
    return pageTitle("EMI collection management", "Review upcoming, due, overdue, paid and partial EMI schedules.") +
      toolbar("Search account or application reference…", ["due", "overdue", "paid", "partial", "unpaid"]) +
      table(
        ["Account", "Installment", "Due date", "EMI", "Paid", "Payment type", "Actual paid date", "DPD", "Status"],
        S.collectionEMI.filter((r) => match(r.account_number + r.application_reference)).map((r) => [
          cell(r.account_number, r.application_reference),
          r.installment,
          fmtDate(r.due_date),
          money(r.emi_amount),
          money(r.paid_amount),
          r.payment_type === "advance" ? "Advance EMI" : "—",
          fmtDate(r.actual_payment_date),
          r.dpd,
          badge(r.status),
        ]),
        "No EMI schedules found",
      );
  }
  if (S.page === "Overdue Accounts") {
    return pageTitle("Overdue accounts", "Delinquency positions calculated from actual EMI due dates and DPD.") +
      toolbar("Search overdue loan account…", ["1-30 DPD", "31-60 DPD", "61-90 DPD", "Above 90 DPD"]) +
      table(
        ["Account", "Outstanding", "Overdue amount", "DPD bucket", "Officer", "Status"],
        S.collectionOverdue.filter((r) => match(r.account_number + r.application_reference)).map((r) => [
          cell(r.account_number, r.application_reference),
          money(r.outstanding_principal),
          money(r.overdue_amount),
          badge(r.dpd_bucket),
          esc(r.collection_officer || "Unassigned"),
          badge(r.collection_status),
        ]),
        "No overdue accounts",
      );
  }
  if (S.page === "Follow-ups") {
    return pageTitle("Customer follow-ups", "Maintain lawful call, message and visit contact history.") +
      toolbar("Search follow-ups…") +
      table(
        ["Account", "Channel", "Status", "Promised amount", "Promised date", "Next follow-up"],
        S.collectionFollowups.map((r) => [
          esc(r.account_number),
          esc(r.channel),
          badge(r.status),
          r.promised_amount ? money(r.promised_amount) : "—",
          r.promised_date ? fmtDate(r.promised_date) : "—",
          r.next_follow_up_at ? fmtDate(r.next_follow_up_at, true) : "—",
        ]),
        "No follow-ups recorded",
      );
  }
  if (S.page === "Field Visits") {
    return pageTitle("Field visits", "Schedule and track authorized collection visits.") +
      toolbar("Search field visits…") +
      table(
        ["Account", "Officer", "Scheduled", "Outcome", "Remarks"],
        S.collectionVisits.map((r) => [
          esc(r.account_number),
          esc(r.collection_officer),
          fmtDate(r.scheduled_at, true),
          badge(r.outcome),
          esc(r.remarks || "—"),
        ]),
        "No field visits scheduled",
      );
  }
  if (S.page === "Assignments") {
    return pageTitle("Collection assignments", "Assign and reassign existing loan accounts.") +
      table(["Account", "Officer", "Status", "Assigned"], S.collectionAssignments.map((r) => [esc(r.account_number), esc(r.collection_officer), badge(r.status), fmtDate(r.assigned_at, true)]), "No assignments");
  }
  if (S.page === "Collection Targets") {
    return pageTitle("Collection targets", "Compare configured daily, weekly and monthly collection targets.") +
      table(["Officer", "Branch", "Period", "Daily", "Weekly", "Monthly"], S.collectionTargets.map((r) => [esc(r.collection_officer || "Branch / Manager"), esc(r.branch || "All"), esc(r.period), money(r.daily_target), money(r.weekly_target), money(r.monthly_target)]), "No targets configured");
  }
  if (S.page === "Escalations") {
    return pageTitle("Escalations", "Review high-risk delinquent accounts and resolution history.") +
      table(["Account", "Raised by", "Assigned to", "Reason", "Status"], S.collectionEscalations.map((r) => [esc(r.account_number), esc(r.raised_by), esc(r.assigned_to || "Unassigned"), esc(r.reason), badge(r.status)]), "No escalations");
  }
  if (S.page === "Reports") {
    return pageTitle("Collection reports", "Generate actual-account PDF and Excel reports.", `${actBtn("collection-report-daily-xlsx", "Daily Excel", "file-spreadsheet")}${actBtn("collection-report-overdue-pdf", "Overdue PDF", "file-text")}${actBtn("collection-report-dpd-xlsx", "DPD Excel", "chart-no-axes-combined")}`) +
      table(["Report", "Source"], [["Daily collection", "Existing schedules and payments"], ["Overdue / DPD", "Actual due dates and DPD"], ["Customer collection", "Loan account records"]], "No report definitions");
  }
  return pageTitle("Collection Manager dashboard", "Real-time collection operations from existing loan accounts.") +
    metrics([
      ["Active accounts", String(m.active_accounts || 0), "Authorized collection portfolio"],
      ["Customers assigned", String(m.customers_assigned || 0), "Across active assignments"],
      ["Outstanding amount", compact(Number(m.outstanding_amount || 0)), "Current principal"],
      ["Overdue amount", compact(Number(m.overdue_amount || 0)), `${m.overdue_accounts || 0} overdue accounts`, "amber"],
      ["Today's collection", compact(Number(m.today_collection_achieved || 0)), "Target " + compact(Number(m.today_collection_target || 0)), "mint"],
      ["Monthly collection", compact(Number(m.monthly_collection_achieved || 0)), "Target " + compact(Number(m.monthly_collection_target || 0)), "mint"],
    ]) +
    `<div class="insights-grid"><section class="panel"><div class="panel-heading"><div><h2>DPD bucket analysis</h2><p>Actual EMI delinquency buckets</p></div></div>${table(["Bucket", "Accounts"], Object.entries(dashboard.dpd_buckets || {}).map(([k,v]) => [badge(k), String(v)]), "No accounts")}</section><section class="panel"><div class="panel-heading"><div><h2>Collection priorities</h2><p>Highest delinquency accounts</p></div></div>${table(["Account", "Overdue", "DPD", "Status"], S.collectionOverdue.slice(0, 7).map((r) => [esc(r.account_number), money(r.overdue_amount), r.dpd, badge(r.dpd_bucket)]), "No overdue accounts")}</section></div>`;
}

function branchDashboardBarChart(title, description, rows, formatter = String) {
  const max = Math.max(1, ...rows.map((row) => Number(row.value || 0)));
  return `<section class="panel branch-chart-panel"><div class="panel-heading"><div><h2>${esc(title)}</h2><p>${esc(description)}</p></div></div>${
    rows.length
      ? `<div class="branch-chart-bars" role="list">${rows.map((row) => {
          const value = Number(row.value || 0);
          const width = Math.max(0, Math.min(100, (value / max) * 100));
          return `<div class="branch-chart-row" role="listitem"><div class="branch-chart-label"><span>${esc(row.label)}</span><strong>${esc(formatter(value))}</strong></div><div class="branch-chart-track"><i style="width:${width}%"></i></div></div>`;
        }).join("")}</div>`
      : empty("No records in this period", "Choose another filter to view available data.")
  }</section>`;
}

function branchDashboardPage(dashboard) {
  const analytics = dashboard.analytics || {};
  const k = analytics.kpis || {};
  const filters = analytics.filters || S.branchDashboardFilters || {};
  const options = analytics.filter_options || {};
  const charts = analytics.charts || {};
  const select = (name, label, value, choices) =>
    `<label class="branch-dashboard-filter"><span>${esc(label)}</span><select data-branch-dashboard-filter="${esc(name)}"><option value="">All ${esc(label.toLowerCase())}</option>${choices.map((choice) => {
      const optionValue = typeof choice === "string" ? choice : choice.value;
      const optionLabel = typeof choice === "string" ? choice : choice.label;
      return `<option value="${esc(optionValue)}" ${value === optionValue ? "selected" : ""}>${esc(optionLabel)}</option>`;
    }).join("")}</select></label>`;
  const periodOptions = [
    ["today", "Today"],
    ["yesterday", "Yesterday"],
    ["7d", "Last 7 days"],
    ["30d", "Last 30 days"],
    ["month", "This month"],
    ["quarter", "This quarter"],
    ["year", "This year"],
    ["all", "All time"],
    ["custom", "Custom range"],
  ];
  const periodLabel = periodOptions.find(([value]) => value === filters.period)?.[1] || "Last 30 days";
  const kpiItems = [
    ["Applications received", String(k.applications_received || 0), periodLabel, "blue"],
    ["Pending verification", String(k.pending_verification || 0), "Submitted or document review", "amber"],
    ["Credit review", String(k.credit_review || 0), "Awaiting credit decision", "lavender"],
    ["Approved applications", String(k.approved_applications || 0), "Approved, sanctioned or accepted", "mint"],
    ["Rejected applications", String(k.rejected_applications || 0), "Recorded credit decisions", "rose"],
    ["Approval rate", k.approval_rate_percent == null ? "—" : `${k.approval_rate_percent}%`, "Of approved and rejected decisions", "mint"],
    ["Rejection rate", k.rejection_rate_percent == null ? "—" : `${k.rejection_rate_percent}%`, "Of approved and rejected decisions", "rose"],
    ["Disbursed loans", String(k.disbursed_loans || 0), "In the selected period", "blue"],
    ["Disbursed amount", compact(Number(k.disbursed_amount || 0)), "Recorded disbursements", "mint"],
    ["Active loan accounts", String(k.active_loan_accounts || 0), "Branch portfolio", "blue"],
    ["Outstanding principal", compact(Number(k.outstanding_principal || 0)), "Current active portfolio", "lavender"],
    ["EMI collections", compact(Number(k.emi_collections || 0)), "Settled payments in period", "mint"],
    ["Collections today", compact(Number(k.collections_today || 0)), "Settled payments today", "mint"],
    ["Collections · 7 days", compact(Number(k.collections_last_7_days || 0)), "Settled in the last 7 days", "mint"],
    ["Collections · month", compact(Number(k.collections_this_month || 0)), "Settled in the current month", "mint"],
    ["Overdue accounts", String(k.overdue_accounts || 0), "Accounts with unpaid past-due EMI", "amber"],
    ["Overdue amount", compact(Number(k.overdue_amount || 0)), "Unpaid amount past due", "rose"],
    ["Collection efficiency", k.collection_efficiency_percent == null ? "—" : `${k.collection_efficiency_percent}%`, "Based on recorded EMI allocations", "blue"],
    ["Average decision time", k.average_decision_days == null ? "—" : `${k.average_decision_days} days`, "From recorded credit decisions", "lavender"],
    ["Monthly target achievement", k.monthly_disbursement_target_percent == null ? "Not configured" : `${k.monthly_disbursement_target_percent}%`, "Against the current branch target", "amber"],
    ["Application target", k.monthly_application_target_percent == null ? "Not configured" : `${k.monthly_application_target_percent}%`, "Current month applications vs target", "blue"],
    ["Collection target", k.monthly_collection_target_percent == null ? "Not configured" : `${k.monthly_collection_target_percent}%`, "Current month collections vs target", "mint"],
    ["Customers served", String(k.customers_served || 0), "Distinct applicants in period", "blue"],
    ["Returning customers", String(k.returning_customers || 0), "More than one application", "lavender"],
    ["Average requested amount", k.average_requested_amount == null ? "—" : compact(Number(k.average_requested_amount)), "Mean amount per application", "blue"],
  ];
  const alerts = analytics.alerts || {};
  const alertRows = [
    ["Applications to review", alerts.pending_applications || 0, "amber"],
    ["Overdue accounts", alerts.overdue_accounts || 0, "rose"],
    ["Open escalations", alerts.open_escalations || 0, "amber"],
    ["Failed payments", alerts.failed_payments || 0, "rose"],
    ["Oldest pending age", k.oldest_pending_age_days == null ? "—" : `${k.oldest_pending_age_days} days`, "amber"],
  ];
  return pageTitle(
    "Branch performance dashboard",
    `${dashboard.branch?.name || S.data.me.branch || "Assigned branch"} · live LOS and LMS activity`,
    `${actBtn("branch-report-xlsx", "Export Excel", "file-spreadsheet")}${actBtn("branch-report-pdf", "Export PDF", "file-text")}`,
  ) +
    `<section class="panel branch-dashboard-filter-panel"><div class="panel-heading"><div><h2>Dashboard filters</h2><p>Filters are applied to records for your authorized branch.</p></div><span class="branch-filter-range">${esc(filters.start || "All available")} – ${esc(filters.end || "")}</span></div><div class="branch-dashboard-filters"><label class="branch-dashboard-filter"><span>Date range</span><select data-branch-dashboard-filter="period">${periodOptions.map(([value, label]) => `<option value="${value}" ${filters.period === value ? "selected" : ""}>${label}</option>`).join("")}</select></label>${select("status", "Application status", filters.status || "", options.statuses || [])}${select("employee", "Employee", filters.employee || "", options.employees || [])}${select("dealer", "Dealer", filters.dealer || "", options.dealers || [])}${select("vehicle_category", "Vehicle category", filters.vehicle_category || "", options.vehicle_categories || [])}${filters.period === "custom" ? `<label class="branch-dashboard-filter"><span>From</span><input type="date" data-branch-dashboard-filter="start" value="${esc(filters.start || "")}"></label><label class="branch-dashboard-filter"><span>To</span><input type="date" data-branch-dashboard-filter="end" value="${esc(filters.end || "")}"></label>` : ""}</div></section>` +
    `<section class="branch-dashboard-kpis">${kpiItems.map(([label, value, detail, tone]) => `<article class="branch-dashboard-kpi ${tone}"><small>${esc(label)}</small><strong>${esc(value)}</strong><span>${esc(detail)}</span></article>`).join("")}</section>` +
    `<div class="branch-dashboard-chart-grid">${branchDashboardBarChart("Application trend", "Applications created by month · last 6 months", (charts.application_trend || []).map((row) => ({ label: row.label, value: row.count })))}${branchDashboardBarChart("EMI collections trend", "Settled payment amounts by month", (charts.collection_trend || []).map((row) => ({ label: row.label, value: row.amount })), (value) => compact(value))}${branchDashboardBarChart("Application pipeline", "Current stage distribution for the selected records", charts.application_status || [])}${branchDashboardBarChart("Days-past-due analysis", "Active accounts grouped by DPD bucket", charts.dpd_buckets || [])}${branchDashboardBarChart("Vehicle category mix", "Application distribution by vehicle type", charts.vehicle_categories || [])}${branchDashboardBarChart("Credit risk profile", "Risk grades recorded during eligibility assessments", charts.credit_risk || [])}</div>` +
    `<section class="panel branch-dashboard-alert-panel"><div class="panel-heading"><div><h2>Items to review</h2><p>Open operational items from the branch records.</p></div></div><div class="branch-dashboard-alerts">${alertRows.map(([label, value, tone]) => `<div class="branch-dashboard-alert ${tone}"><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`).join("")}</div></section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>Employee performance</h2><p>Recorded leads, application activity and credit decisions.</p></div></div>${table(["Employee", "Role", "Leads", "Applications", "Credit decisions"], (analytics.employee_performance || []).map((row) => [esc(row.name), esc(row.role), String(row.leads), String(row.applications), String(row.decisions)]), "No employee activity recorded")}</section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>Dealer performance</h2><p>Application count and requested amount by recorded dealer.</p></div></div>${table(["Dealer", "Applications", "Requested amount"], (analytics.dealer_performance || []).map((row) => [esc(row.name), String(row.applications), money(row.requested_amount)]), "No dealer applications recorded")}</section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>Recent applications</h2><p>Latest applications matching the active filters.</p></div></div>${table(["Reference", "Customer", "Product", "Requested", "Submitted", "Status"], (analytics.recent_applications || []).map((row) => [esc(row.id), esc(row.customer || owner(row.owner)), esc(row.product || "—"), money(row.amount), fmtDate(row.date), badge(row.stage)]), "No branch applications in this period")}</section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>Recent activity</h2><p>Recorded credit decisions, disbursements and EMI collections.</p></div></div>${table(["Activity", "Reference", "Details", "Actor", "Date"], (analytics.recent_activities || []).map((row) => [esc(row.type), esc(row.reference), esc(row.description), esc(row.actor || "—"), fmtDate(row.date, true)]), "No recent activity recorded")}</section>`;
}

function branchPortal() {
  const dashboard = S.branchDashboard || { branch: {}, metrics: {} };
  const m = dashboard.metrics || {};
  if (S.page === "Dashboard") return branchDashboardPage(dashboard);
  if (S.page === "Loan Disbursement Management")
    return branchDisbursementPage();
  if (S.page === "Branch Overview") {
    return pageTitle("Branch overview", "Assigned branch details and enterprise operational statistics.") +
      facts([
        ["Branch", dashboard.branch?.name || S.data.me.branch],
        ["Branch code", dashboard.branch?.code || "—"],
        ["Branch ID", dashboard.branch?.id || "—"],
        ["State", dashboard.branch?.state || "—"],
        ["District", dashboard.branch?.district || "—"],
        ["City", dashboard.branch?.city || "—"],
        ["Outlet type", dashboard.branch?.outletType || "—"],
        ["Address", dashboard.branch?.address || "—"],
        ["Contact", dashboard.branch?.contactNumber || "—"],
        ["Branch manager", dashboard.branch?.branchManager || "—"],
        ["Manager employee ID", dashboard.branch?.managerEmployeeId || "—"],
        ["Manager contact", dashboard.branch?.managerContactNumber || "—"],
        ["Operational status", dashboard.branch?.operationalStatus || "Active"],
      ]) +
      metrics([
        ["Employees", String(m.total_employees || 0), `${m.active_employees || 0} active`],
        ["Applications", String(m.total_applications || 0), `${m.new_applications || 0} new`, "amber"],
        ["Approved", String(m.approved_applications || 0), compact(Number(m.total_approved_amount || 0)), "mint"],
        ["Disbursed", String(m.disbursed_applications || 0), compact(Number(m.total_disbursed_amount || 0)), "mint"],
        ["Outstanding", compact(Number(m.outstanding_amount || 0)), "Active loan portfolio"],
        ["Overdue", compact(Number(m.overdue_amount || 0)), `${m.overdue_accounts || 0} overdue accounts`, "amber"],
      ]);
  }
  if (S.page === "Employee Management") {
    return pageTitle("Branch employee management", "View Sales, Loan, Credit, Finance, and Collection employees across branches.") +
      `<p class="muted">${S.branchEmployees.length} employees across the workspace.</p>` +
      toolbar("Search employee name, role, ID or department…") +
      table(
        ["Employee", "Employee ID", "Role", "Department", "Mobile", "Email", "Branch", "Joining date", "Reporting manager", "Status"],
        S.branchEmployees.filter((p) => match([
          p.name,
          p.email,
          p.mobile,
          p.employee_id,
          p.role,
          p.department,
          p.reporting_manager,
        ].join(" "))).map((p) => [
          person(p.name, p.email),
          esc(p.employee_id || "—"),
          esc(p.role),
          esc(p.department || "—"),
          esc(p.mobile || "—"),
          esc(p.email || "—"),
          esc(p.branch || "—"),
          p.joining_date ? fmtDate(p.joining_date) : "—",
          esc(p.reporting_manager || "—"),
          badge(p.active ? "Active" : "Inactive"),
        ]),
        "No branch employees",
      );
  }
  if (S.page === "Customer Management") {
    return pageTitle("Branch customer management", "Customers and applications assigned to this branch.") +
      toolbar("Search customer name, mobile or email…") +
      table(
        ["Customer", "Mobile", "Email", "Employment", "Income", "KYC", "Applications", "Branch"],
        S.branchCustomers.filter((customer) => match([
          customer.name,
          customer.mobile,
          customer.email,
          customer.employer,
        ].join(" "))).map((customer) => [
          person(customer.name, customer.email),
          esc(customer.mobile || "—"),
          esc(customer.email || "—"),
          esc(customer.employer || customer.employment || "—"),
          money(customer.income),
          badge(customer.kyc || "Not verified"),
          String(customer.application_count || 0),
          esc(customer.branch || "—"),
        ]),
        "No branch customers",
      );
  }
  if (S.page === "Loan Applications") {
    return pageTitle("Branch loan applications", "Monitor branch applications and processing status.") +
      toolbar("Search application, customer or product…") +
      table(
        ["Reference", "Customer", "Product", "Requested", "Officer", "Submitted", "Status"],
        S.branchApplications.filter((a) => match(a.id + a.product + (a.customer || owner(a.owner)))).map((a) => [
          esc(a.id),
          esc(a.customer || owner(a.owner)),
          esc(a.product),
          money(a.amount),
          esc(a.officer || "Unassigned"),
          fmtDate(a.date),
          badge(a.stage),
        ]),
        "No branch applications",
      );
  }
  if (S.page === "Sales Performance") {
    const sales = S.branchSales || {};
    return pageTitle("Branch sales performance", "Sales officer pipeline and conversion performance.") +
      metrics([
        ["Total leads", String(sales.total_leads || 0), "Assigned branch leads"],
        ["Qualified leads", String(sales.qualified_leads || 0), "Ready for conversion"],
        ["Converted leads", String(sales.converted_leads || 0), "Applications created", "mint"],
      ]) +
      table(
        ["Sales officer", "Total leads", "Converted leads"],
        (sales.officer_performance || []).map((row) => [esc(row.sales_officer), row.total_leads, row.converted_leads]),
        "No sales performance",
      ) +
      table(
        ["Lead", "Mobile", "Vehicle", "Status", "Follow-up", "Application", "Sales officer"],
        (sales.leads || []).map((lead) => [
          person(lead.name, lead.email),
          esc(lead.mobile),
          esc(lead.vehicle),
          badge(lead.status),
          lead.follow_up_at ? fmtDate(lead.follow_up_at) : "—",
          esc(lead.application_reference || "—"),
          esc(lead.sales_officer),
        ]),
        "No branch sales leads",
      );
  }
  if (S.page === "Disbursement Monitoring") {
    return pageTitle("Disbursement monitoring", "View disbursement records; fund movement remains with Finance.") +
      table(
        ["Application", "Loan account", "Approved", "Disbursed", "Date", "Finance reference", "Status"],
        S.branchDisbursements.map((row) => [
          esc(row.application_reference),
          esc(row.loan_account || "—"),
          money(row.approved_amount),
          money(row.disbursement_amount),
          fmtDate(row.disbursement_date),
          esc(row.finance_reference),
          badge(row.status),
        ]),
        "No disbursement records",
      ) +
      table(
        ["Activity", "Application", "Reference", "Amount", "Date", "Status", "Details"],
        S.branchFinanceActivity.map((activity) => [
          esc(activity.type),
          esc(activity.application_reference || "—"),
          esc(activity.reference || "—"),
          activity.amount ? money(activity.amount) : "—",
          fmtDate(activity.date),
          badge(activity.status || "Recorded"),
          esc(activity.description || "—"),
        ]),
        "No finance activity",
      );
  }
  if (S.page === "Collection Monitoring") {
    const collections = S.branchCollections || {};
    return pageTitle("Branch collection monitoring", "Existing EMI, overdue and DPD portfolio.") +
      metrics([
        ["Active accounts", String(collections.active_accounts || 0), "In assigned branch"],
        ["Outstanding", compact(Number(collections.outstanding_amount || 0)), "Current principal"],
        ["Overdue EMI", compact(Number(collections.overdue_emi || 0)), "Actual due schedules", "amber"],
        ["Overdue customers", String(collections.overdue_customers || 0), "Require follow-up"],
      ]) +
      table(
        ["DPD bucket", "Accounts"],
        Object.entries(collections.dpd_analysis || {}).map(([bucket, count]) => [badge(bucket), String(count)]),
        "No collection data",
      );
  }
  if (S.page === "Escalations") {
    return pageTitle("Branch escalations", "Application, credit, disbursement, collection and operational issues.") +
      table(
        ["Category", "Reference", "Reason", "Assigned to", "Status"],
        S.branchEscalations.map((row) => [
          esc(row.category),
          esc(row.reference || "—"),
          esc(row.reason),
          esc(row.assigned_to || "Regional / Head Office"),
          badge(row.status),
        ]),
        "No branch escalations",
      );
  }
  if (S.page === "Reports & Analytics") {
    return pageTitle("Branch reports & analytics", "Export branch application and operational reports.") +
      `${actBtn("branch-report-xlsx", "Export branch report · Excel", "file-spreadsheet")}${actBtn("branch-report-pdf", "Export branch report · PDF", "file-text")}`;
  }
  if (S.page === "Dealer Management") {
    return pageTitle("Dealer management", "Dealer association and branch referral activity.") +
      table(
        ["Dealer", "Applications", "Disbursed", "Status"],
        S.branchDisbursements.reduce((dealers, row) => {
          const name = row.dealer || "Unassigned dealer";
          const found = dealers.find((dealer) => dealer.name === name);
          if (found) found.disbursed++;
          else dealers.push({ name, applications: 1, disbursed: row.status === "Disbursed" ? 1 : 0 });
          return dealers;
        }, []).map((row) => [esc(row.name), row.applications, row.disbursed, badge("Monitoring")]),
        "No dealer activity",
      );
  }
  if (S.page === "Loan Operations") {
    return pageTitle("Branch loan operations", "Processing, verification, credit and disbursement queue.") +
      table(
        ["Reference", "Customer", "Stage", "Officer", "Date"],
        S.branchApplications.map((a) => [
          esc(a.id),
          esc(a.customer || owner(a.owner)),
          badge(a.stage),
          esc(a.officer || "Unassigned"),
          fmtDate(a.date),
        ]),
        "No branch applications",
      ) +
      table(
        ["Application", "Milestone", "Actor", "Role", "Date"],
        S.branchApplications.flatMap((application) =>
          (application.workflow_history || application.history || [])
            .filter((event) => !event.internal)
            .map((event) => [
              esc(application.id),
              esc(event.action || "Updated"),
              esc(event.actor || "—"),
              esc(event.role || "—"),
              fmtDate(event.date, true),
            ]),
        ),
        "No workflow milestones recorded",
      );
  }
  return pageTitle("Branch workspace", "Enterprise branch operations overview.") +
    metrics([
      ["Applications", String(m.total_applications || 0), "Branch applications"],
      ["Employees", String(m.total_employees || 0), "Assigned employees"],
      ["Approved", String(m.approved_applications || 0), "Credit decisions"],
      ["Disbursed", String(m.disbursed_applications || 0), "Completed disbursements"],
    ]);
}

function branchDisbursementPage() {
  const cases = S.branchDisbursementCases || [];
  const transactions = cases.flatMap((item) => item.transactions || []);
  const successful = transactions.filter(
    (item) => item.status === "succeeded" && !item.is_sandbox,
  );
  const today = iso();
  const month = today.slice(0, 7);
  const amountFor = (items) =>
    items.reduce((sum, item) => sum + Number(item.amount || 0), 0);
  const pending = cases.filter((item) =>
    ["ready_for_branch", "awaiting_head_office"].includes(item.status),
  );
  const rowsFor = (statuses) =>
    cases
      .filter((item) => statuses.includes(item.status))
      .map((item) => [
        cell(item.application_reference, item.owner),
        esc(item.branch),
        money(item.approved_amount),
        badge(item.status.replaceAll("_", " ")),
        arrow("disbursement-case", item.id, "Review"),
      ]);
  const history = cases.flatMap((item) =>
    (item.history || []).map((event) => [
      esc(item.application_reference),
      esc(event.action.replaceAll("_", " ")),
      esc(event.actor_role),
      fmtDate(event.created_at, true),
      badge(event.new_status.replaceAll("_", " ")),
    ]),
  );
  return pageTitle(
    "Loan Disbursement Management",
    "Review assigned-branch cases. Approval and payment execution are separate, auditable steps.",
  ) +
    metrics([
      ["Pending approvals", String(pending.length), "Ready for review", "amber"],
      ["Pending amount", money(amountFor(pending)), "Awaiting Branch / Head Office review", "amber"],
      ["Approved", String(cases.filter((item) => item.status === "approved").length), "Awaiting permitted execution"],
      ["Disbursed amount", money(amountFor(successful)), "Verified provider transactions", "mint"],
      ["Today's disbursements", String(successful.filter((item) => item.confirmed_at?.slice(0, 10) === today).length), today],
      ["Monthly disbursements", String(successful.filter((item) => item.confirmed_at?.slice(0, 7) === month).length), month],
      ["Failed transactions", String(transactions.filter((item) => item.status === "failed").length), "Provider-confirmed failures", "amber"],
    ]) +
    `<section class="panel"><div class="panel-heading"><div><h2>Pending Disbursement Approvals</h2><p>Finance-verified applications for your assigned branch.</p></div></div>${table(
      ["Application", "Branch", "Approved amount", "Status", ""],
      rowsFor(["ready_for_branch", "awaiting_head_office"]),
      "No pending approvals",
    )}</section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>Approved for Disbursement</h2><p>Approval alone does not mark a loan as disbursed.</p></div></div>${table(
      ["Application", "Branch", "Approved amount", "Status", ""],
      rowsFor(["approved"]),
      "No approved disbursements",
    )}</section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>Disbursement Processing</h2><p>Provider accepted the request; wait for a verified final result.</p></div></div>${table(
      ["Application", "Branch", "Amount", "Status", ""],
      rowsFor(["processing"]),
      "No transfers in processing",
    )}</section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>Successfully Disbursed</h2><p>Only confirmed provider transactions activate the LMS account.</p></div></div>${table(
      ["Application", "Branch", "Amount", "Status", ""],
      rowsFor(["disbursed"]),
      "No successful disbursements",
    )}</section>` +
    `<div class="insights-grid"><section class="panel"><div class="panel-heading"><div><h2>Failed Disbursements</h2><p>Provider failures require Finance review before retry.</p></div></div>${table(
      ["Application", "Branch", "Amount", "Status", ""],
      rowsFor(["failed"]),
      "No failed transactions",
    )}</section><section class="panel"><div class="panel-heading"><div><h2>Rejected and on hold</h2><p>Cases remain visible with their decision history.</p></div></div>${table(
      ["Application", "Branch", "Amount", "Status", ""],
      rowsFor(["rejected", "on_hold"]),
      "No rejected or held cases",
    )}</section></div><section class="panel"><div class="panel-heading"><div><h2>Disbursement History</h2><p>Immutable action trail for visible branch cases.</p></div></div>${table(
      ["Application", "Action", "Role", "Date", "Result"],
      history,
      "No disbursement history",
    )}</section></div>`;
}

function disbursementOversightPage() {
  const cases = S.adminDisbursementCases || [];
  return pageTitle(
    "Disbursement Oversight",
    "Review Branch Manager cases routed to Head Office because they exceed configured authority.",
  ) + table(
    ["Application", "Branch", "Approved amount", "Status", ""],
    cases.map((item) => [
      cell(item.application_reference, item.owner),
      esc(item.branch),
      money(item.approved_amount),
      badge(item.status.replaceAll("_", " ")),
      arrow("disbursement-case", item.id, "Review"),
    ]),
    "No cases awaiting Head Office review",
  );
}

function branchDirectoryPage() {
  const rows = S.branchDirectory || [];
  const filters = S.branchDirectoryFilters;
  const canManageDirectory =
    ["Administrator", "Super Administrator", "System Administrator"].includes(
      S.data.role,
    ) && S.data.capabilities?.includes("branches.manage");
  const states = [
    ["", "Select state"],
    ...(S.branchDirectoryStates || []).map((state) => [state.state_id, state.state]),
  ];
  const districts = [
    ["", "Select district"],
    ...(S.branchDirectoryDistricts || []).map((district) => [
      district.district_id,
      district.district,
    ]),
  ];
  const cities = [
    ["", "Select city"],
    ...(S.branchDirectoryCities || []).map((city) => [city.city_id, city.city]),
  ];
  const selected = rows.find((branch) => String(branch.id) === String(S.branchDirectorySelection));
  const managers = (S.branchDirectoryManagers || []).filter(
    (manager) =>
      !manager.branch_directory_id ||
      String(manager.branch_directory_id) === String(selected?.id),
  );
  const managerOptions = [
    ["", "Unassigned"],
    ...managers.map((manager) => [
      manager.id,
      `${manager.name}${manager.employee_id ? ` — ${manager.employee_id}` : ""}`,
    ]),
  ];
  return pageTitle(
    "Branch directory",
    "Browse verified branches by state, district and city. Operational records remain restricted to your assigned branch.",
  ) +
    (canManageDirectory && S.branchDirectoryDashboard
      ? `<section class="panel"><h2>Head Office overview</h2>${metrics([
          ["Official outlets", String(S.branchDirectoryDashboard.total_outlets || 0), "Matching selected geography"],
          ["Verified", String(S.branchDirectoryDashboard.verified_locations || 0), "Verified locations"],
          ["Active branches", String(S.branchDirectoryDashboard.active_branches || 0), "Operational locations"],
          ["Applications", String(S.branchDirectoryDashboard.loan_statistics?.applications || 0), "Matching branch records"],
          ["Disbursed", money(S.branchDirectoryDashboard.loan_statistics?.disbursed_amount || 0), "Recorded disbursements", "mint"],
          ["EMI collections", money(S.branchDirectoryDashboard.loan_statistics?.emi_collections || 0), "Settled payments"],
          ["Outstanding", money(S.branchDirectoryDashboard.loan_statistics?.outstanding_amount || 0), "Open loan accounts"],
        ])}${table(
          ["State", "Applications", "Pending", "Approved", "Rejected", "Disbursed", "Loan amount", "Collections"],
          Object.entries(S.branchDirectoryDashboard.state_application_statistics || {}).map(([state, row]) => [
            esc(state || "Not specified"),
            row.applications,
            row.pending_applications,
            row.approved_applications,
            row.rejected_applications,
            row.disbursed_applications,
            money(row.requested_amount),
            money(row.emi_collections),
          ]),
          "No state application records",
        )}</section>`
      : "") +
    (canManageDirectory
      ? `<section class="panel"><h2>Official directory import</h2><p class="muted">Preview the official CSV first. Review new, updated and unchanged rows before applying the import; changed outlets return to verification.</p><form id="branch-directory-import" data-form="branch-directory-import"><div class="form-grid"><label class="form-field"><span>Official outlet CSV</span><input class="form-control" type="file" name="file" accept=".csv,text/csv" required></label></div><div class="form-actions"><button class="action-btn btn-navy" type="submit">Preview import${ic("upload", 14)}</button></div></form>${S.branchDirectoryImportPreview ? `<div class="info-note">${esc(JSON.stringify(S.branchDirectoryImportPreview.counts))} records previewed. Review the rows and confirm to apply.</div><button type="button" class="action-btn btn-lightline" data-act="branch-directory-import-apply">Confirm and apply import${ic("check", 14)}</button>${table(["Action", "Outlet", "Type", "State", "City", "Missing fields"], S.branchDirectoryImportPreview.records.map((row) => [esc(row.action), esc(row.branch_name), esc(row.outlet_type), esc(row.state || "—"), esc(row.city || "—"), esc((row.verification_flags || []).join(", ") || "None")]), "No import records")}` : ""}</section>`
      : "") +
    `<section class="panel"><form id="branch-directory-search" data-form="branch-directory-search"><div class="form-grid">` +
    field("State", select("state_id", states, filters.state_id, 'data-branch-directory-filter="state"')) +
    field("District", select("district_id", districts, filters.district_id, 'data-branch-directory-filter="district"')) +
    field("City", select("city_id", cities, filters.city_id, 'data-branch-directory-filter="city"')) +
    field("Search name, code, city or PIN", inp("search", filters.search, "search", 'data-branch-directory-filter="search"')) +
    `</div><div class="form-actions"><button class="action-btn btn-navy" type="submit">Apply filters${ic("search", 14)}</button></div></form><p class="muted">${filters.city_id ? `${rows.length} verified outlet${rows.length === 1 ? "" : "s"} available in the selected city.` : "Select a city to display its verified outlets."}</p></section>` +
    (selected
      ? `<section class="panel"><h2>${esc(selected.branch_name)}</h2>${facts([
          ["Outlet type", selected.outlet_type],
          ["Branch code", selected.branch_code || "Not listed"],
          ["State", selected.state || "Not listed"],
          ["District", selected.district || "Not listed"],
          ["City", selected.city || "Not listed"],
          ["Location", selected.location || "Not listed"],
          ["Address", selected.address || "Not listed"],
          ["PIN code", selected.pincode || "Not listed"],
          ["Contact", selected.contact_number || "Not listed"],
          ["Email", selected.email || "Not listed"],
          ["Working hours", selected.working_hours || "Not listed"],
          ["Branch manager", selected.branch_manager_details?.name || "Not assigned"],
          ["Employee ID", selected.branch_manager_details?.employee_id || "Not listed"],
          ["Manager contact", selected.branch_manager_details?.contact_number || "Not listed"],
        ])}${selected.official_page_url ? `<a href="${esc(selected.official_page_url)}" target="_blank" rel="noopener noreferrer">Official outlet page</a>` : ""}${selected.google_maps_url ? ` · <a href="${esc(selected.google_maps_url)}" target="_blank" rel="noopener noreferrer">Google Maps</a>` : ""}${canManageDirectory ? selected.verified && selected.operational_status === "Active" ? `<form id="branch-directory-assignment" data-form="branch-directory-assignment"><div class="form-grid">${field("Primary branch manager", select("branch_manager", managerOptions, selected.branch_manager || ""))}${field("Acting branch manager", select("acting_manager", managerOptions, selected.acting_manager || ""))}</div><div class="form-actions"><button class="action-btn btn-navy" type="submit">Save manager assignment${ic("check", 14)}</button></div><p class="muted">Only existing active Branch Manager profiles can be assigned.</p></form>` : `<p class="muted">Manager allocation is available after this outlet is verified and active.</p>` : ""}</section>`
      : empty("Choose a branch", rows.length ? "Use View details in the branch list to view its published details." : filters.city_id ? "No verified branches are available in this city." : "Select a state, district and city to view verified branches.")) +
    table(
      ["Branch", "Code", "Type", "State", "City", "Contact", "Status", "Details"],
      rows.map((branch) => [
        esc(branch.branch_name),
        esc(branch.branch_code || "—"),
        esc(branch.outlet_type),
        esc(branch.state || "—"),
        esc(branch.city || "—"),
        esc(branch.contact_number || "—"),
        esc(branch.operational_status || (branch.verified ? "Verified" : "Under Verification")),
        `<button class="row-link" type="button" data-branch-outlet="${esc(branch.id)}">View details${ic("chevron-right", 12)}</button>`,
      ]),
      "No outlet records found",
    );
}
function financeAuditDashboardPage() {
  const dashboard = S.financeAuditDashboard;
  if (!dashboard)
    return `<section class="panel">${empty("Loading Finance & Audit data", "Metrics are calculated from the selected workspace's lending database.")}</section>`;
  const kpis = dashboard.kpis || {};
  const items = [
    ["Successful disbursements", kpis.successful_disbursements, "Provider-confirmed records", "mint"],
    ["Total disbursed", money(kpis.total_disbursed_amount), dashboard.branch, "blue"],
    ["Pending payments", kpis.pending_disbursement_payments, "Approved or processing", "amber"],
    ["Failed transactions", kpis.failed_transactions, "Recorded attempts", "amber"],
    ["Pending approvals", kpis.pending_financial_approvals, "Finance / Branch review", "blue"],
    ["EMI collections", money(kpis.total_emi_collections), `${kpis.settled_emi_payments} settled payments`, "mint"],
    ["Pending EMI", money(kpis.pending_emi_amount), `${kpis.pending_emi_installments} due installments`, "amber"],
  ];
  if (kpis.pending_registration_requests !== null)
    items.push([
      "Registration requests",
      kpis.pending_registration_requests,
      "Awaiting authorized review",
      "blue",
    ]);
  const charts = dashboard.charts || {};
  const branchChoices = ["CFO", "Audit Manager", "Administrator", "Super Administrator", "System Administrator"].includes(S.data.role)
    ? [["", "All branches"], ...(S.data.branches || []).map((branch) => [branch.name, branch.name])]
    : [[S.data.me.branch, S.data.me.branch]];
  const filters = S.financeAuditFilters || {};
  return (
    pageTitle(
      "Finance & Audit Dashboard",
      "Live operational finance data from LOS disbursements and LMS collections.",
      badge(`${dashboard.mode} DATA`, dashboard.mode === "DEMO" ? "amber" : "mint"),
    ) +
    `<section class="panel fda-filter-panel"><form data-form="finance-audit-filters" class="fda-filters">${field("From", inp("date_from", filters.date_from, "date"))}${field("To", inp("date_to", filters.date_to, "date"))}${field("Branch", select("branch", branchChoices, filters.branch))}<button class="action-btn btn-navy" type="submit">Apply filters${ic("arrow-right", 14)}</button></form></section>` +
    metrics(items) +
    `<div class="branch-dashboard-chart-grid">${branchDashboardBarChart("Monthly loan disbursements", "Settled loan payments · by month", (charts.monthly_disbursements || []).map((row) => ({ label: row.month, value: Number(row.amount) })), compact)}${branchDashboardBarChart("Monthly EMI collections", "Settled LMS payments · by month", (charts.monthly_emi_collections || []).map((row) => ({ label: row.month, value: Number(row.amount) })), compact)}</div>` +
    note(
      "Accounts Payable, Accounts Receivable, expenses, and audit assignments are not yet connected to this first implementation slice; their values are not represented as zero.",
      "info",
    )
  );
}
function financeAuditDisbursementsPage() {
  const rows = (S.financeAuditDisbursements || [])
    .filter((item) =>
      match(
        item.application_reference +
          item.customer +
          item.branch +
          item.transaction_reference +
          item.status,
      ),
    )
    .map((item) => [
      cell(item.application_reference, item.customer),
      esc(item.branch || "—"),
      money(item.approved_amount),
      badge(item.status.replaceAll("_", " ")),
      badge(item.branch_approval_status),
      esc(item.transaction_reference || "—"),
      item.demo_only ? badge("DEMO ONLY", "amber") : badge("LIVE", "mint"),
    ]);
  return (
    pageTitle(
      "LOS Disbursements",
      "Read-only view of existing approval, disbursement, and provider transaction records.",
    ) +
    toolbar("Search application, customer, branch, or reference…") +
    table(
      ["Application / customer", "Branch", "Amount", "Status", "Branch approval", "Transaction reference", "Mode"],
      rows,
      "No disbursement records match this workspace and branch.",
    )
  );
}
function financeAuditCollectionsPage() {
  const data = S.financeAuditCollections || {};
  const paymentRows = (data.payments?.results || []).map((item) => [
    cell(item.application_reference, item.customer),
    esc(item.account_number),
    esc(item.branch || "—"),
    money(item.amount),
    cell(
      item.payment_type === "advance" ? "Advance EMI" : "Regular EMI",
      (item.installment_numbers || []).map((number) => `#${number}`).join(", "),
    ),
    badge(item.status),
    esc(item.method),
    esc(item.receipt_number || item.bank_reference || "—"),
    fmtDate(item.received_at),
  ]);
  const dueRows = (data.due_installments?.results || []).map((item) => [
    cell(item.application_reference, item.customer),
    esc(item.account_number),
    esc(item.branch || "—"),
    esc(`#${item.installment_number} · ${fmtDate(item.due_date)}`),
    money(item.emi_amount),
    money(item.paid_amount),
    money(item.outstanding_amount),
    badge(item.status),
    esc(item.payment_type === "advance" ? "Advance EMI" : "—"),
    fmtDate(item.actual_payment_date),
  ]);
  return (
    pageTitle(
      "LMS EMI Collections",
      "Read-only reconciliation view of existing EMI schedules and recorded payment transactions.",
    ) +
    `<section class="panel"><div class="panel-heading"><div><h2>Payment transactions</h2><p>Existing LMS collection records, including advance EMI allocations</p></div></div>${table(["Application / customer", "Loan account", "Branch", "Amount", "Payment type / EMIs", "Status", "Method", "Receipt / reference", "Received"], paymentRows, "No EMI payment records found.")}</section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>Due installments</h2><p>Unpaid, partially paid, or overdue schedules</p></div></div>${table(["Application / customer", "Loan account", "Branch", "Installment", "EMI", "Paid", "Outstanding", "Status", "Payment type", "Actual payment"], dueRows, "No pending EMI installments found.")}</section>`
  );
}
function financeAuditRegistrationsPage() {
  if (S.data?.demo) {
    return (
      pageTitle(
        "Finance & Audit Registration Requests",
        "Pending employee registrations are stored in the live institution workspace.",
      ) +
      empty(
        "Live administrator access required",
        "This demo workspace cannot view or manage live registration requests. Sign in with an authorized administrator account for the live institution.",
      )
    );
  }
  const rows = (S.financeAuditRegistrations || []).map((item) => [
    cell(item.full_name, item.employee_id),
    esc(item.email),
    esc(`${item.department} · ${item.designation}`),
    esc(item.branch),
    badge(item.status),
    fmtDate(item.created_at),
    item.status === "pending"
      ? `<div class="row-actions"><button class="action-btn btn-navy" data-act="fda-registration-review" data-operation="approve" data-id="${esc(item.id)}">${ic("check", 15)}Approve</button><button class="action-btn btn-lightline" data-act="fda-registration-review" data-operation="invite" data-id="${esc(item.id)}">${ic("send", 15)}Issue invitation</button><button class="action-btn btn-lightline" data-act="fda-registration-review" data-operation="reject" data-id="${esc(item.id)}">Reject</button></div>`
      : "—",
  ]);
  return (
    pageTitle(
      "Finance & Audit Registration Requests",
      "Review each request, approve it directly, or issue a one-time invitation link that activates only this registered employee.",
    ) +
    table(
      ["Employee", "Official email", "Department / designation", "Branch", "Status", "Submitted", "Review"],
      rows,
      "No registration requests are awaiting review.",
    )
  );
}
function customerClosurePage() {
  const demoPreview = isCustomerDemoPreview();
  const rows = (S.closureLoans || []).map((loan) => {
    const latestNoc = (loan.noc_requests || [])[0];
    const actions = demoPreview
      ? `<span class="tiny-tag">${(loan.certificates || []).map((certificate) => `${esc(certificate.certificate_type)} certificate · sample`).join("<br>") || "Actions disabled in demo"}</span>`
      : `<div>${loan.status === "closed" && !["requested", "finance_verified", "approval_pending", "approved", "issued"].includes(latestNoc?.status) ? actBtn("noc-request", "Request NOC", "file-check-2", loan.account_number) : ""}${loan.status !== "closed" ? actBtn("foreclosure-request", "Request foreclosure", "file-check-2", loan.account_number) : ""}${latestNoc ? `<span class="tiny-tag">NOC ${esc(latestNoc.status.replaceAll("_", " "))}</span>` : ""}${(loan.certificates || []).map((certificate) => actBtn("certificate-download", `Download ${certificate.certificate_type}`, "download", certificate.id)).join("")}</div>`;
    return [
      cell(loan.account_number, `${loan.vehicle_registration || "Registration pending"} · ${loan.vehicle}`),
      money(loan.sanctioned_amount),
      money(loan.outstanding_principal),
      `${loan.emis_paid} / ${loan.total_emis}`,
      esc(loan.next_emi_due_date || "—"),
      badge(loan.status),
      actions,
    ];
  });
  const requests = (S.foreclosureRequests || []).map((item) => [
    cell(item.request_number, item.account_number),
    badge(item.status),
    esc(item.statement_number || "Not prepared"),
    item.total_payable ? money(item.total_payable) : "—",
    item.total_payable
      ? demoPreview
        ? "Sample statement"
        : actBtn("foreclosure-statement", "View statement", "file-text", item.request_id)
      : "—",
  ]);
  return pageTitle("Loan Foreclosure & Closure", demoPreview ? "Sample foreclosure, settlement, and NOC records for preview." : "Request an early loan payoff, track the verified quote, and access certificates issued after closure.") +
    (demoPreview
      ? note(
          "Demo data only. Foreclosure requests, statements, and certificates are not actionable in this preview.",
          "info",
          "warm",
        )
      : "") +
    `<section class="panel"><div class="panel-heading"><div><h2>My loan accounts</h2><p>Account balances and servicing details from your LMS records.</p></div></div>${table(["Loan account / vehicle","Sanctioned","Outstanding principal","EMIs paid","Next EMI","Status","Actions"], rows, "No loan accounts are available.")}</section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>Foreclosure requests</h2><p>Requests, statements and payment status.</p></div></div>${table(["Request / account","Status","Statement","Payable",""], requests, "No foreclosure requests yet.")}</section>`;
}
function financeForeclosurePage() {
  const rows = (S.financeForeclosureRequests || []).map((item) => [
    cell(item.request_number, `${item.account_number} · ${item.branch || ""}`),
    esc(item.customer_id),
    badge(item.status),
    item.total_payable ? money(item.total_payable) : "—",
    esc(item.quote_valid_until ? fmtDate(item.quote_valid_until) : "—"),
    item.status === "calculating"
      ? actBtn("foreclosure-verify", "Verify calculation", "check", item.request_id, "btn-navy")
      : item.status === "requested" || !item.total_payable
      ? actBtn("foreclosure-calculate", "Calculate quote", "calculator", item.request_id, "btn-navy")
      : "—",
  ]);
  const nocRows = (S.financeNOCRequests || []).map((item) => {
    const role = S.data.role;
    const canVerify = S.data.capabilities?.includes("finance.reconcile") &&
      ["Finance Manager", "CFO", "Administrator", "Super Administrator", "System Administrator"].includes(role);
    const canApprove = (role === "Branch Manager" && S.data.capabilities?.includes("accounts.read")) ||
      (S.data.capabilities?.includes("finance.post") &&
        ["Branch Manager", "CFO", "Administrator", "Super Administrator", "System Administrator"].includes(role));
    const canIssue = S.data.capabilities?.includes("finance.post");
    const action = item.status === "requested" && canVerify
      ? actBtn("noc-verify", "Verify settlement", "check", item.request_id, "btn-navy")
      : item.status === "finance_verified" && canApprove
        ? actBtn("noc-approve", "Approve issuance", "shield-check", item.request_id, "btn-navy")
        : item.status === "approved" && canIssue
          ? actBtn("noc-issue", "Issue and download", "file-check-2", item.request_id, "btn-navy")
          : item.status === "issued" && item.certificate_id
            ? actBtn("noc-download", "Download NOC", "download", item.certificate_id)
            : "—";
    return [
      cell(item.request_number, item.account_number),
      esc(item.customer_name),
      esc(item.branch || "—"),
      badge(item.status),
      action,
    ];
  });
  return pageTitle("Loan Foreclosure Management", "Review customer requests and prepare quote breakdowns from recorded loan schedules.") +
    `<section class="panel">${table(["Request / loan","Customer","Status","Total payable","Quote valid until","Action"], rows, "No foreclosure requests.")}</section>` +
    `<section class="panel"><div class="panel-heading"><div><h2>NOC issuance workflow</h2><p>Finance verification, authorized approval, and controlled certificate issuance for fully closed loans.</p></div></div>${table(["NOC request / loan","Customer","Branch","Status","Action"], nocRows, "No NOC requests are awaiting review.")}</section>`;
}
export function renderPage() {
  if (!allowed(S.page))
    return `<section class="panel">${empty("Restricted workspace", "This module is not available for your role.")}</section>`;
  if (S.page === "Finance & Audit Dashboard") return financeAuditDashboardPage();
  if (S.page === "LOS Disbursements") return financeAuditDisbursementsPage();
  if (S.page === "LMS EMI Collections") return financeAuditCollectionsPage();
  if (S.page === "Advance EMI Transactions") return advanceEMIFinancePage();
  if (S.page === "Advance EMI Audit Log") return advanceEMIAuditPage();
  if (S.page === "Loan Foreclosure & Closure") return customerClosurePage();
  if (S.page === "Loan Foreclosure Management") return financeForeclosurePage();
  if (S.page === "Registration Requests") return financeAuditRegistrationsPage();
  if (S.page === "All Branches") return branchDirectoryPage();
  if (
    S.data.role === "Branch Manager" &&
    [
      "Dashboard",
      "Branch Overview",
      "Employee Management",
      "Customer Management",
      "Loan Applications",
      "Sales Performance",
      "Loan Operations",
      "Disbursement Monitoring",
      "Loan Disbursement Management",
      "Collection Monitoring",
      "Dealer Management",
      "Escalations",
      "Reports & Analytics",
    ].includes(S.page)
  )
    return branchPortal();
  if (
    S.data.role === "Collection Manager" &&
    [
      "Dashboard",
      "Customer Management",
      "EMI Collections",
      "Overdue Accounts",
      "Collection Officers",
      "Assignments",
      "Follow-ups",
      "Field Visits",
      "Collection Targets",
      "Escalations",
      "Reports",
    ].includes(S.page)
  )
    return collectionPortal();
  if (
    S.data.role === "Sales Officer" &&
    ["Dashboard", "Sales leads", "Dealer network", "Performance"].includes(S.page)
  )
    return salesPortal();
  if (S.page === "Disbursement Oversight")
    return disbursementOversightPage();
  if (S.page === "Loan Disbursement Payment")
    if (!S.data.demoDisbursementPaymentsEnabled)
      return `<section class="panel">${empty("DEMO NEFT / RTGS simulator unavailable", "The demo payment simulator is disabled for this deployment. Enable it with LENDORA_DEMO_PAYMENTS_ENABLED=1.")}</section>`;
  if (S.page === "Loan Disbursement Payment")
    return financeDemoPaymentDesk();
  switch (S.page) {
    case "Dashboard":
      return S.data.role === "Customer Support Executive"
        ? support()
        : overview();
    case "Applications":
    case "Credit review":
    case "Sanctions":
      return applicationList();
    case "Loan accounts":
      return accounts();
    case "Loan products":
      return products();
    case "Documents":
      return docs();
    case "Payments":
      return paymentPage();
    case "Advance EMI Payment":
      return advanceEMIPaymentPage();
    case "Customers":
      return customers();
    case "My profile":
      return profile();
    case "Support center":
      return support();
    case "Notifications":
      return notices();
    case "Reports":
      return reports();
    case "Audit log":
      return auditLog();
    case "Administration":
      return admin();
    case "Statements":
      return statements();
    case "EMI calculator":
      return calculator();
    case "Disbursements":
      return financeDesk();
    case "Collections":
    case "Reconciliation":
      return financeDesk();
    default:
      return empty("Page not found");
  }
}
