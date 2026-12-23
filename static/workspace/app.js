import {
  S,
  $,
  ic,
  esc,
  icons,
  initials,
  api,
  download,
  refreshAccess,
  reload,
  toast,
  modal,
  closeModal,
  getPage,
  navigate,
  empty,
  actBtn,
} from "./core.js";
import {
  renderPage,
  groups,
  titles,
  allowed,
  updateCalculator,
  isCustomerDemoPreview,
} from "./pages.js";
import {
  action,
  submit,
  specialClick,
  dialogChange,
  dialogInput,
  showAuth,
} from "./dialogs.js";
let loading = false,
  painting = false;
const busy = new WeakSet();
let profilePictureActor = "";
let profilePictureRequest = 0;
let loadingSales = false,
  refreshSalesPending = false;
let loadingBranch = false;
let branchDashboardLoadVersion = 0;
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
  "Administrator",
  "Super Administrator",
  "System Administrator",
];
let loadingFinanceAudit = false;
function clearProfilePicture() {
  profilePictureRequest += 1;
  if (S.profilePictureUrl) URL.revokeObjectURL(S.profilePictureUrl);
  S.profilePictureUrl = "";
  profilePictureActor = "";
}
async function loadProfilePicture(force = false) {
  if (!S.data) return false;
  const actor = `${S.data.me.id || ""}:${S.data.role}:${S.portalContext}`;
  if (!force && actor === profilePictureActor) return true;
  profilePictureActor = actor;
  profilePictureRequest += 1;
  const request = profilePictureRequest;
  if (S.profilePictureUrl) URL.revokeObjectURL(S.profilePictureUrl);
  S.profilePictureUrl = "";
  try {
    const blob = await api("profile-picture/", "GET", null, { blob: true });
    if (request !== profilePictureRequest || !S.data) return false;
    if (blob.size > 0) S.profilePictureUrl = URL.createObjectURL(blob);
  } catch (error) {
    if (request === profilePictureRequest) toast(error.message, true);
    return false;
  }
  if (request === profilePictureRequest && S.data) render();
  return request === profilePictureRequest && Boolean(S.data);
}
async function loadFinanceAuditData() {
  const page = S.page;
  const advancePage = [
    "Advance EMI Transactions",
    "Advance EMI Audit Log",
  ].includes(page);
  const canLoadAdvancePage =
    S.data?.role === "Finance Manager" ||
    FINANCE_AUDIT_ROLES.includes(S.data?.role);
  if (page === "Registration Requests" && S.data?.demo) return;
  if (
    loadingFinanceAudit ||
    (advancePage
      ? !canLoadAdvancePage
      : S.portalContext !== "finance_audit" ||
        !FINANCE_AUDIT_ROLES.includes(S.data?.role))
  )
    return;
  const filters = S.financeAuditFilters || {};
  const query = new URLSearchParams(
    Object.entries(filters).filter(([, value]) => value),
  ).toString();
  loadingFinanceAudit = true;
  try {
    if (page === "Finance & Audit Dashboard") {
      S.financeAuditDashboard = await api(
        "finance-audit/dashboard/" + (query ? `?${query}` : ""),
      );
    } else if (page === "LOS Disbursements") {
      const result = await api(
        "finance-audit/disbursements/" + (query ? `?${query}` : ""),
      );
      S.financeAuditDisbursements = result.results || [];
    } else if (page === "LMS EMI Collections") {
      S.financeAuditCollections = await api(
        "finance-audit/emi-collections/" + (query ? `?${query}` : ""),
      );
    } else if (page === "Registration Requests") {
      const result = await api("finance-audit/registrations/review/?status=pending");
      S.financeAuditRegistrations = result.results || [];
    } else if (page === "Advance EMI Transactions") {
      const result = await api("finance/advance-emi/transactions/");
      S.financeAdvanceEMITransactions = result.results || [];
      if (S.data.capabilities?.includes("finance.reconcile"))
        S.financeAdvanceEMIReconciliation = await api(
          "finance/advance-emi/reconciliation/",
        );
    } else if (page === "Advance EMI Audit Log") {
      const result = await api("audit/advance-emi/logs/");
      S.advanceEMIAuditLogs = result.results || [];
    } else {
      return;
    }
    if (S.page === page) render();
  } catch (error) {
    toast("Finance & Audit data: " + error.message, true);
  } finally {
    loadingFinanceAudit = false;
  }
}
let loadingAdvanceEMI = false;
let loadingCustomerEMI = false;
async function loadCustomerEMIData() {
  if (
    loadingCustomerEMI ||
    S.page !== "Payments" ||
    S.data?.role !== "Customer" ||
    isCustomerDemoPreview()
  )
    return;
  loadingCustomerEMI = true;
  try {
    const [schedule, history] = await Promise.all([
      api("/api/customer/emi-schedule/"),
      api("/api/customer/payment-history/"),
    ]);
    S.customerEMISchedules = schedule.results || [];
    S.customerEMIPayments = history.results || [];
    if (S.page === "Payments") render();
  } catch (error) {
    toast("EMI repayment data: " + error.message, true);
  } finally {
    loadingCustomerEMI = false;
  }
}
function demoDate(daysFromToday) {
  const date = new Date();
  date.setDate(date.getDate() + daysFromToday);
  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-");
}
function loadDemoAdvanceEMIData() {
  const accountNumber = "DEMO-AL-2026-001";
  S.advanceEMILoans = [
    {
      account_number: accountNumber,
      application_reference: "DEMO-APP-2026-001",
      customer_name: "Demo Customer",
      vehicle_registration_number: "DEMO-REG-001",
      vehicle_model: "Demo SUV",
      sanctioned_amount: "900000.00",
      outstanding_principal: "635000.00",
      emi_amount: "17850.00",
      total_emis: 60,
      emis_paid: 18,
      emis_pending: 42,
      next_emi_due_date: demoDate(30),
      advance_emi_eligible: true,
    },
  ];
  S.advanceEMIAccount = accountNumber;
  S.advanceEMISchedule = [19, 20, 21].map((number, index) => ({
    id: `DEMO-EMI-${number}`,
    installment_number: number,
    due_date: demoDate(30 * (index + 1)),
    emi_amount: "17850.00",
    paid_amount: "0.00",
    outstanding_amount: "17850.00",
    status: "due",
    eligible: true,
    reserved: false,
  }));
  S.advanceEMISelected = [19, 20];
  S.advanceEMIHistory = [
    {
      payment_id: "DEMO-ADV-0001",
      receipt_number: "DEMO-ADV-0001",
      account_number: accountNumber,
      amount: "35700.00",
      status: "settled",
      payment_date: demoDate(-30),
      installments: [
        { installment_number: 17 },
        { installment_number: 18 },
      ],
    },
  ];
}
function loadDemoClosureData() {
  S.closureLoans = [
    {
      account_number: "DEMO-AL-2026-001",
      vehicle_registration: "DEMO-REG-001",
      vehicle: "Demo SUV",
      sanctioned_amount: "900000.00",
      outstanding_principal: "635000.00",
      emis_paid: 18,
      total_emis: 60,
      next_emi_due_date: demoDate(30),
      status: "active",
      certificates: [],
    },
    {
      account_number: "DEMO-AL-2025-009",
      vehicle_registration: "DEMO-REG-009",
      vehicle: "Demo Sedan",
      sanctioned_amount: "750000.00",
      outstanding_principal: "0.00",
      emis_paid: 48,
      total_emis: 48,
      next_emi_due_date: null,
      status: "closed",
      certificates: [{ id: "DEMO-NOC-0009", certificate_type: "NOC" }],
    },
  ];
  S.foreclosureRequests = [
    {
      request_id: "DEMO-FC-0001",
      request_number: "DEMO-FC-2026-0001",
      account_number: "DEMO-AL-2026-001",
      status: "verified",
      statement_number: "DEMO-FC-STAT-0001",
      total_payable: "642850.00",
    },
  ];
}
async function loadCustomerAdvanceEMIData() {
  if (
    loadingAdvanceEMI ||
    S.page !== "Advance EMI Payment"
  )
    return;
  if (isCustomerDemoPreview()) {
    loadDemoAdvanceEMIData();
    render();
    return;
  }
  if (S.data?.role !== "Customer") return;
  loadingAdvanceEMI = true;
  try {
    const [loans, history] = await Promise.all([
      api("advance-emi/eligible-loans/"),
      api("advance-emi/history/"),
    ]);
    S.advanceEMILoans = loans.results || [];
    S.advanceEMIHistory = history.results || [];
    if (
      !S.advanceEMILoans.some(
        (item) => item.account_number === S.advanceEMIAccount,
      )
    )
      S.advanceEMIAccount = S.advanceEMILoans[0]?.account_number || "";
    if (S.advanceEMIAccount) {
      const schedule = await api(
        `advance-emi/schedule/${encodeURIComponent(S.advanceEMIAccount)}/`,
      );
      S.advanceEMISchedule = schedule.results || [];
    } else {
      S.advanceEMISchedule = [];
    }
    S.advanceEMISelected = (S.advanceEMISelected || []).filter((number) =>
      S.advanceEMISchedule.some(
        (item) =>
          Number(item.installment_number) === Number(number) && item.eligible,
      ),
    );
    if (S.page === "Advance EMI Payment") render();
  } catch (error) {
    toast("Advance EMI data: " + error.message, true);
  } finally {
    loadingAdvanceEMI = false;
  }
}
let loadingClosureData = false;
async function loadClosureData() {
  if (loadingClosureData || !S.data) return;
  const page = S.page;
  if (
    page !== "Loan Foreclosure & Closure" &&
    page !== "Loan Foreclosure Management"
  )
    return;
  if (isCustomerDemoPreview() && page === "Loan Foreclosure & Closure") {
    loadDemoClosureData();
    render();
    return;
  }
  loadingClosureData = true;
  try {
    if (page === "Loan Foreclosure & Closure") {
      const [loans, requests] = await Promise.all([
        api("lms/loan-closure/my-loans/"),
        api("lms/foreclosure/my-requests/"),
      ]);
      S.closureLoans = loans.results || [];
      S.foreclosureRequests = requests.results || [];
    } else {
      const [requests, nocRequests] = await Promise.all([
        S.data.capabilities?.includes("finance.records.read")
          ? api("finance/foreclosure/requests/")
          : Promise.resolve({ results: [] }),
        api("finance/noc-requests/"),
      ]);
      S.financeForeclosureRequests = requests.results || [];
      S.financeNOCRequests = nocRequests.results || [];
    }
    if (S.page === page) render();
  } catch (error) {
    toast("Loan closure data: " + error.message, true);
  } finally {
    loadingClosureData = false;
  }
}
function branchDashboardUrl() {
  const params = new URLSearchParams();
  Object.entries(S.branchDashboardFilters || {}).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  const query = params.toString();
  return "branch/dashboard/" + (query ? `?${query}` : "");
}
async function loadBranchDashboard() {
  const requestVersion = ++branchDashboardLoadVersion;
  const value = await api(branchDashboardUrl());
  if (requestVersion !== branchDashboardLoadVersion) return;
  S.branchDashboard = value;
  S.branchDashboardFilters = {
    ...S.branchDashboardFilters,
    ...(value.analytics?.filters || {}),
  };
  render();
}
let branchDirectoryLoadVersion = 0;
let branchDirectoryImportFile = null;
function canManageBranchDirectory() {
  return (
    ["Administrator", "Super Administrator", "System Administrator"].includes(
      S.data?.role,
    ) && S.data.capabilities?.includes("branches.manage")
  );
}
async function loadBranchDirectory() {
  if (
    S.page !== "All Branches" ||
    !S.data ||
    (S.data.role !== "Branch Manager" && !canManageBranchDirectory())
  )
    return;
  const loadVersion = ++branchDirectoryLoadVersion;
  try {
    const query = new URLSearchParams(
      Object.entries(S.branchDirectoryFilters).filter(([, value]) => value),
    );
    query.set("page_size", "100");
    query.set("verified", "true");
    const stateId = S.branchDirectoryFilters.state_id;
    const districtId = S.branchDirectoryFilters.district_id;
    const dashboardQuery = new URLSearchParams(
      Object.entries(S.branchDirectoryFilters).filter(([key, value]) =>
        value && ["state_id", "district_id", "city_id"].includes(key),
      ),
    );
    const [states, districts, cities, managers, dashboard, first] = await Promise.all([
      api("locations/states/"),
      stateId
        ? api(`locations/districts/?state_id=${encodeURIComponent(stateId)}`)
        : Promise.resolve({ results: [] }),
      districtId
        ? api(`locations/cities/?district_id=${encodeURIComponent(districtId)}`)
        : Promise.resolve({ results: [] }),
      canManageBranchDirectory()
        ? api("branches/managers/")
        : Promise.resolve({ results: [] }),
      canManageBranchDirectory()
        ? api(`branches/dashboard/?${dashboardQuery.toString()}`)
        : Promise.resolve(null),
      S.branchDirectoryFilters.city_id
        ? api(`branches/?${query.toString()}`)
        : Promise.resolve({ results: [], pages: 1 }),
    ]);
    const pages = [];
    for (let page = 2; page <= first.pages; page++)
      pages.push(api(`branches/?${query.toString()}&page=${page}`));
    const remaining = await Promise.all(pages);
    if (loadVersion !== branchDirectoryLoadVersion) return;
    S.branchDirectory = [
      ...(first.results || []),
      ...remaining.flatMap((result) => result.results || []),
    ];
    S.branchDirectoryStates = states.results || [];
    S.branchDirectoryDistricts = districts.results || [];
    S.branchDirectoryCities = cities.results || [];
    S.branchDirectoryManagers = managers.results || [];
    S.branchDirectoryDashboard = dashboard;
    if (
      !S.branchDirectory.some(
        (branch) => String(branch.id) === String(S.branchDirectorySelection),
      )
    )
      S.branchDirectorySelection = "";
    render();
  } catch (error) {
    if (loadVersion === branchDirectoryLoadVersion) toast(error.message, true);
  }
}
async function submitBranchDirectoryImport(file, apply = false) {
  if (!file) throw new Error("Choose the official outlet CSV file.");
  const form = new FormData();
  form.append("file", file);
  if (apply) form.append("apply", "true");
  const result = await api("admin/branches/import/", "POST", form);
  S.branchDirectoryImportPreview = apply ? null : result;
  toast(
    apply
      ? "Official outlet import applied. Changed records require verification."
      : `Import preview: ${result.counts.new} new, ${result.counts.updated} updated, ${result.counts.unchanged} unchanged.`,
  );
  if (apply) await loadBranchDirectory();
  else render();
}
async function assignBranchManager(form) {
  const branchId = S.branchDirectorySelection;
  if (!branchId) throw new Error("Select an outlet before assigning a manager.");
  const values = new FormData(form);
  await api(`admin/branches/${encodeURIComponent(branchId)}/assign-manager/`, "POST", {
    branch_manager: values.get("branch_manager") || "",
    acting_manager: values.get("acting_manager") || "",
  });
  toast("Branch manager assignment updated.");
  await loadBranchDirectory();
}
let loadingWorkflowDisbursements = false;
async function loadWorkflowDisbursements() {
  if (loadingWorkflowDisbursements) return;
  const role = S.data?.role;
  if (!["Finance Manager", "Branch Manager", "Administrator", "Super Administrator", "System Administrator"].includes(role)) return;
  loadingWorkflowDisbursements = true;
  try {
    if (role === "Finance Manager") {
      const ready = await api("finance/disbursements/ready/");
      S.financeDisbursements = ready.results || [];
      if (
        S.data?.demoDisbursementPaymentsEnabled &&
        S.page === "Loan Disbursement Payment"
      ) {
        const query = new URLSearchParams(
          Object.entries(S.financeDemoFilters || {}).filter(([, value]) => value),
        );
        const [demoCases, demoPayments, demoHistory, centralAccounts] = await Promise.all([
          api("finance/demo-disbursements/"),
          api("finance/demo-payments/?" + query.toString()),
          api("finance/demo-disbursement-history/"),
          api("finance/demo-central-accounts/"),
        ]);
        S.financeDemoDisbursements = demoCases.results || [];
        S.financeDemoPayments = demoPayments.results || [];
        S.financeDemoMetrics = demoPayments.metrics || {};
        S.financeDemoHistory = demoHistory.results || [];
        S.financeDemoCentralAccounts = centralAccounts.results || [];
      }
    } else {
      const cases = await api("branch/disbursements/cases/");
      S.branchDisbursementCases = cases.results || [];
      S.adminDisbursementCases = (cases.results || []).filter((item) => item.status === "awaiting_head_office");
      if (
        S.data?.demoDisbursementPaymentsEnabled &&
        S.page === "Administration" &&
        ["Administrator", "Super Administrator", "System Administrator"].includes(role)
      ) {
        const centralAccounts = await api("finance/demo-central-accounts/");
        S.financeDemoCentralAccounts = centralAccounts.results || [];
      }
    }
    render();
  } catch (error) {
    toast("Disbursement queue: " + error.message, true);
  } finally {
    loadingWorkflowDisbursements = false;
  }
}
async function loadBranchData() {
  if (loadingBranch || S.data?.role !== "Branch Manager") return;
  loadingBranch = true;
  const dashboardRequestVersion = ++branchDashboardLoadVersion;
  try {
    const requests = [
      ["dashboard", branchDashboardUrl(), (value) => {
        if (dashboardRequestVersion !== branchDashboardLoadVersion) return;
        S.branchDashboard = value;
        S.branchDashboardFilters = {
          ...S.branchDashboardFilters,
          ...(value.analytics?.filters || {}),
        };
      }],
      ["branch profile", "branch/profile/", (value) => { S.branchProfile = value.results || []; }],
      ["employees", "branch/employees/", (value) => { S.branchEmployees = value.results || []; }],
      ["customers", "branch/customers/", (value) => { S.branchCustomers = value.results || []; }],
      ["applications", "branch/applications/", (value) => { S.branchApplications = value.results || []; }],
      ["sales performance", "branch/sales-performance/", (value) => { S.branchSales = value; }],
      ["disbursements", "branch/disbursements/", (value) => { S.branchDisbursements = value.results || []; }],
      ["finance activity", "branch/finance-activity/", (value) => { S.branchFinanceActivity = value.results || []; }],
      ["collections", "branch/collections/", (value) => { S.branchCollections = value; }],
      ["escalations", "branch/escalations/", (value) => { S.branchEscalations = value.results || []; }],
    ];
    const results = await Promise.allSettled(
      requests.map(([, url]) => api(url)),
    );
    const failures = [];
    results.forEach((result, index) => {
      if (result.status === "fulfilled") {
        requests[index][2](result.value);
      } else {
        failures.push(
          `${requests[index][0]}: ${result.reason?.message || "request failed"}`,
        );
      }
    });
    render();
    if (failures.length)
      toast(`Some branch data could not be loaded. ${failures.join("; ")}`, true);
  } catch (error) {
    toast(error.message, true);
  } finally {
    loadingBranch = false;
  }
}
let loadingCollection = false;
async function loadCollectionData() {
  if (loadingCollection || S.data?.role !== "Collection Manager")
    return;
  loadingCollection = true;
  try {
    const dashboard = await api("collection/dashboard/");
    S.collectionDashboard = dashboard;
    if (["Customer Management", "EMI Collections", "Overdue Accounts", "Follow-ups", "Field Visits", "Collection Targets", "Escalations", "Assignments", "Dashboard"].includes(S.page)) {
      const [customers, emi, overdue, followups, visits] = await Promise.all([
        api("collection/customers/"),
        api("collection/emi/"),
        api("collection/overdue/"),
        api("collection/followups/"),
        api("collection/field-visits/"),
      ]);
      S.collectionCustomers = customers.results || [];
      S.collectionEMI = emi.results || [];
      S.collectionOverdue = overdue.results || [];
      S.collectionFollowups = followups.results || [];
      S.collectionVisits = visits.results || [];
    }
    if (S.data.role === "Collection Manager") {
      const [assignments, targets, escalations] = await Promise.all([
        api("collection/assignments/"),
        api("collection/targets/"),
        api("collection/escalations/"),
      ]);
      S.collectionAssignments = assignments.results || [];
      S.collectionTargets = targets.results || [];
      S.collectionEscalations = escalations.results || [];
    }
    render();
  } catch (error) {
    toast(error.message, true);
  } finally {
    loadingCollection = false;
  }
}
async function loadSalesData() {
  if (S.data?.role !== "Sales Officer") return;
  if (loadingSales) {
    refreshSalesPending = true;
    return;
  }
  loadingSales = true;
  try {
    const [dashboard, leads, dealers, targets] = await Promise.all([
      api("sales/dashboard/"),
      api("sales/leads/"),
      api("sales/dealers/"),
      api("sales/targets/"),
    ]);
    S.salesDashboard = dashboard;
    S.salesLeads = leads.results || [];
    S.salesDealers = dealers.results || [];
    S.salesTargets = targets;
    render();
  } catch (error) {
    toast(error.message, true);
  } finally {
    loadingSales = false;
    if (refreshSalesPending) {
      refreshSalesPending = false;
      loadSalesData();
    }
  }
}
function render() {
  if (!S.data) return;
  const d = S.data;
  const searchFocus = document.activeElement?.id === "list-search",
    pos = searchFocus ? document.activeElement.selectionStart : 0;
  $("#workspace-main").innerHTML = renderPage();
  $("#crumb-current").textContent = S.page;
  $("#role-label").textContent =
    d.role === "Administrator"
      ? "Administration"
      : d.role === "Customer"
        ? "Customer portal"
        : d.role;
  $("#side-name").textContent = d.me.name;
  $("#side-role").textContent = d.displayRole || d.role;
  for (const id of ["#top-avatar", "#side-avatar"]) {
    const e = $(id);
    e.innerHTML = S.profilePictureUrl
      ? `<img src="${esc(S.profilePictureUrl)}" alt="">`
      : esc(initials(d.me.name));
    e.classList.toggle(
      "photo",
      !S.profilePictureUrl && d.demo && d.role === "Administrator",
    );
    e.classList.toggle("has-profile-picture", Boolean(S.profilePictureUrl));
  }
  $("#notice-dot").hidden = !d.notices.some((n) => !n.read);
  $("#sidebar-nav").innerHTML = groups(d.role)
    .map(
      ([label, items]) =>
        `<div class="nav-group"><small>${label}</small>${items
          .filter(([p]) => allowed(p))
          .map(
            ([p, icon]) =>
              `<button class="nav-item ${S.page === p ? "current" : ""}" data-nav="${esc(p)}" title="${esc(p)}" ${S.page === p ? 'aria-current="page"' : ""}>${ic(icon, 17)}<span>${esc(p)}</span>${p === "Applications" ? `<b>${d.applications.length}</b>` : ""}</button>`,
          )
          .join("")}</div>`,
    )
    .join("");
  document.title = "POTLA FINANCE SOLUTIONS · " + (titles[S.page] || S.page);
  if (searchFocus && $("#list-search")) {
    const el = $("#list-search");
    el.focus();
    el.setSelectionRange(pos, pos);
  }
  if (S.page === "EMI calculator") updateCalculator();
  icons();
}
function go() {
  S.page = getPage();
  S.q = "";
  S.filter = "All statuses";
  S.tab = "";
  S.sort = "Newest first";
  S.pageNo = 0;
  document.body.classList.remove("nav-open");
  closeModal();
  render();
  loadSalesData();
  loadCollectionData();
  loadBranchData();
  loadWorkflowDisbursements();
  loadFinanceAuditData();
  loadCustomerAdvanceEMIData();
  loadCustomerEMIData();
  loadClosureData();
  loadBranchDirectory();
  window.scrollTo(0, 0);
  if (S.page === "Audit log" && S.data?.role === "Administrator")
    api("audit/?page_size=100")
      .then((j) => {
        S.accessEvents = j.results;
        if (S.page === "Audit log") render();
      })
      .catch((e) => toast(e.message, true));
}
function signInPage() {
  document.body.classList.add("signed-out");
  document.body.classList.add("potla-auth");
  const financeAudit = location.pathname.startsWith("/finance-audit");
  $("#workspace-main").innerHTML =
    `<section class="auth-welcome"><div class="auth-brand"><img src="${$('#workspace-main').dataset.potlaLogo}" alt="POTLA FINANCE SOLUTIONS logo" width="56" height="56"><span>POTLA FINANCE SOLUTIONS<small>${financeAudit ? "FINANCE & AUDIT PORTAL" : "AUTO LOAN LOS & LMS"}</small></span></div><h1>${financeAudit ? "Finance operations with controlled access." : "Your auto lending workspace."}</h1><p>${financeAudit ? "Review branch-scoped disbursements and EMI collections using your authorized finance or audit role." : "Sign in to manage applications, loan accounts, and repayments."}</p><div>${actBtn("auth-login", "Sign in", "log-in", "", "btn-navy")}${actBtn("auth-register", "Register", "user-round-plus")}${actBtn("demo", financeAudit ? "Explore Finance & Audit demo" : "Explore demo", "layers-3")}${financeAudit ? "" : `<a class="action-btn btn-lightline" href="/finance-audit/login/">Finance &amp; Audit Portal${ic("arrow-up-right", 14)}</a>`}</div></section>`;
  icons();
}
window.addEventListener("hashchange", go);
window.addEventListener("lendora:update", () => {
  document.body.classList.remove("signed-out");
  document.body.classList.remove("potla-auth");
  loadProfilePicture();
  render();
  loadSalesData();
  loadCollectionData();
  loadBranchData();
  loadWorkflowDisbursements();
  loadFinanceAuditData();
  loadCustomerAdvanceEMIData();
  loadCustomerEMIData();
  loadClosureData();
  loadBranchDirectory();
});
window.addEventListener("lendora:profile-picture-updated", (event) => {
  loadProfilePicture(true).then((loaded) => event.detail?.resolve?.(loaded));
});
window.addEventListener("lendora:sales-update", loadSalesData);
window.addEventListener("lendora:render", render);
window.addEventListener("lendora:signedout", () => {
  clearProfilePicture();
  closeModal();
  const roleRoutes = {
    "customer": "/customer/login/",
    "loan_officer": "/loan-officer/login/",
    "credit_manager": "/credit-manager/login/",
    "finance_manager": S.portalContext === "finance_audit"
      ? "/finance-audit/login/"
      : "/finance-manager/login/",
    "cfo": "/finance-audit/login/",
    "accounts_manager": "/finance-audit/login/",
    "accounts_executive": "/finance-audit/login/",
    "accounts_payable_executive": "/finance-audit/login/",
    "accounts_receivable_executive": "/finance-audit/login/",
    "treasury_manager": "/finance-audit/login/",
    "budget_manager": "/finance-audit/login/",
    "internal_auditor": "/finance-audit/login/",
    "audit_manager": "/finance-audit/login/",
    "compliance_officer": "/finance-audit/login/",
    "administrator": "/administrator/login/",
    "branch_manager": "/branch-manager/login/",
    "customer_support_executive": "/customer-support/login/",
    "sales_officer": "/sales-officer/login/",
    "collection_manager": "/collection-manager/login/",
  };
  const roleCode = (S.logoutRole || S.data?.role) ? {
    "Customer": "customer",
    "Loan Officer": "loan_officer",
    "Credit Manager": "credit_manager",
    "Finance Manager": "finance_manager",
    "CFO": "cfo",
    "Accounts Manager": "accounts_manager",
    "Accounts Executive": "accounts_executive",
    "Accounts Payable Executive": "accounts_payable_executive",
    "Accounts Receivable Executive": "accounts_receivable_executive",
    "Treasury Manager": "treasury_manager",
    "Budget Manager": "budget_manager",
    "Internal Auditor": "internal_auditor",
    "Audit Manager": "audit_manager",
    "Compliance Officer": "compliance_officer",
    "Administrator": "administrator",
    "Branch Manager": "branch_manager",
    "Customer Support Executive": "customer_support_executive",
    "Sales Officer": "sales_officer",
    "Collection Manager": "collection_manager",
  }[S.logoutRole || S.data?.role] : "";
  const target = roleRoutes[roleCode];
  if (target && location.pathname !== target) {
    S.data = null;
    S.access = "";
    history.replaceState(null, "", target);
  }
  signInPage();
  showAuth("login", roleCode || "");
});
window.addEventListener("lendora:expired", () => {
  clearProfilePicture();
  S.access = "";
  S.data = null;
  signInPage();
  showAuth("login");
});
document.addEventListener("click", async (e) => {
  const el = e.target.closest("button,a[data-act]");
  if (!el) return;
  if (el.disabled) return;
  if (specialClick(el)) return;
  if (el.dataset.nav) {
    closeModal();
    document.body.classList.remove("nav-open");
    navigate(el.dataset.nav);
    return;
  }
  if (el.dataset.pageNo != null) {
    S.pageNo = Math.max(0, Number(el.dataset.pageNo));
    render();
    return;
  }
  if (el.dataset.branchOutlet) {
    S.branchDirectorySelection = el.dataset.branchOutlet;
    render();
    return;
  }
  if (el.dataset.act === "branch-directory-import-apply") {
    try {
      await submitBranchDirectoryImport(branchDirectoryImportFile, true);
    } catch (error) {
      toast(error.message, true);
    }
    return;
  }
  if (el.dataset.series) {
    S.chartSeries =
      S.chartSeries === el.dataset.series ? "Both products" : el.dataset.series;
    render();
    return;
  }
  if (el.dataset.tab) {
    S.tab = el.dataset.tab;
    S.pageNo = 0;
    S.q = "";
    S.filter = "All statuses";
    render();
    return;
  }
  if (el.id === "mobile-scrim") {
    document.body.classList.remove("nav-open");
    return;
  }
  const key = el.dataset.act;
  if (!key) return;
  if (key === "noc-request") {
    modal(
      "Request No Objection Certificate",
      `<form data-form="noc-request" data-account="${esc(el.dataset.id)}"><p class="modal-intro">Check eligibility and submit an NOC request for this fully closed loan account. Settlement closures require separate approved documentation.</p><input type="hidden" name="account_number" value="${esc(el.dataset.id)}"><label class="form-field"><span>Remarks</span><textarea class="form-control" name="remarks" maxlength="500" placeholder="Reason for RTO or authority submission"></textarea></label><p class="form-error" hidden></p><button class="action-btn btn-navy" type="submit">${ic("send", 15)}Check and submit</button></form>`,
      "NO OBJECTION CERTIFICATE",
    );
    return;
  }
  if (key === "foreclosure-request") {
    modal(
      "Request loan foreclosure",
      `<form data-form="foreclosure-request" data-account="${esc(el.dataset.id)}"><p class="modal-intro">Submit a request for a verified foreclosure statement. Charges and payable amount are calculated from the loan account and approved product policy.</p><input type="hidden" name="loan_account_number" value="${esc(el.dataset.id)}"><label class="form-field"><span>Preferred payment date</span><input class="form-control" type="date" name="preferred_payment_date" min="${new Date().toISOString().slice(0, 10)}"></label><label class="form-field"><span>Reason for foreclosure</span><textarea class="form-control" name="foreclosure_reason" required minlength="10" maxlength="500"></textarea></label><label class="form-field"><span>Contact number</span><input class="form-control" name="contact_number" maxlength="24"></label><label class="form-field"><span>Email address</span><input class="form-control" type="email" name="email" maxlength="254"></label><label class="form-field"><span>Additional remarks</span><textarea class="form-control" name="additional_remarks"></textarea></label><p class="form-error" hidden></p><button class="action-btn btn-navy" type="submit">${ic("send", 15)}Submit request</button></form>`,
      "LOAN CLOSURE",
    );
    return;
  }
  if (key === "foreclosure-calculate") {
    try {
      await api("finance/foreclosure/calculate/", "POST", {
        request_id: Number(el.dataset.id),
      });
      toast("Foreclosure quote calculated.");
      await loadClosureData();
    } catch (error) {
      toast(error.message, true);
    }
    return;
  }
  if (key === "foreclosure-verify") {
    try {
      await api("finance/foreclosure/verify/", "POST", {
        request_id: Number(el.dataset.id),
        verified: true,
      });
      toast("Foreclosure calculation verified.");
      await loadClosureData();
    } catch (error) {
      toast(error.message, true);
    }
    return;
  }
  if (key === "noc-verify" || key === "noc-approve") {
    try {
      const operation = key === "noc-verify" ? "verify" : "approve";
      await api(
        `lms/noc-requests/${encodeURIComponent(el.dataset.id)}/${operation}/`,
        "POST",
        {},
      );
      toast(operation === "verify" ? "NOC financial checks verified." : "NOC issuance approved.");
      await loadClosureData();
    } catch (error) {
      toast(error.message, true);
    }
    return;
  }
  if (key === "noc-issue") {
    try {
      const item = (S.financeNOCRequests || []).find(
        (request) => String(request.request_id) === String(el.dataset.id),
      );
      if (!item?.closure_id) throw new Error("Approved loan closure was not found.");
      const certificate = await api("lms/certificates/generate-noc/", "POST", {
        closure_id: item.closure_id,
      });
      await download(
        `lms/certificates/${encodeURIComponent(certificate.certificate_id)}/download/`,
        `${certificate.certificate_number.replaceAll("/", "-")}.pdf`,
      );
      toast("POTLA FINANCE SOLUTIONS NOC issued and downloaded.");
      await loadClosureData();
    } catch (error) {
      toast(error.message, true);
    }
    return;
  }
  if (key === "noc-download") {
    try {
      await download(
        `lms/certificates/${encodeURIComponent(el.dataset.id)}/download/`,
        `POTLA-NOC-${el.dataset.id}.pdf`,
      );
    } catch (error) {
      toast(error.message, true);
    }
    return;
  }
  if (key === "foreclosure-statement") {
    try {
      const statement = await api(
        `lms/foreclosure/statement/${encodeURIComponent(el.dataset.id)}/`,
      );
      modal(
        "Foreclosure statement",
        `<p class="modal-intro"><strong>${esc(statement.company)}</strong><br>${esc(statement.statement_number)} · ${esc(statement.account_number)}</p><div class="detail-grid"><div><small>Outstanding principal</small><strong>${esc(statement.outstanding_principal)}</strong></div><div><small>Accrued interest</small><strong>${esc(statement.accrued_interest)}</strong></div><div><small>Charges and tax</small><strong>${esc(statement.foreclosure_charges)} + ${esc(statement.applicable_tax)}</strong></div><div><small>Total payable</small><strong>${esc(statement.total_foreclosure_amount)}</strong></div><div><small>Valid until</small><strong>${esc(statement.valid_until)}</strong></div></div>${statement.expired ? '<p class="form-help">This statement has expired. Ask the finance team to recalculate it.</p>' : ""}`,
        "FORECLOSURE QUOTE",
      );
    } catch (error) {
      toast(error.message, true);
    }
    return;
  }
  if (key === "certificate-download") {
    try {
      await download(
        `lms/certificates/${encodeURIComponent(el.dataset.id)}/download/`,
        `loan-certificate-${el.dataset.id}.pdf`,
      );
    } catch (error) {
      toast(error.message, true);
    }
    return;
  }
  if (key === "menu") {
    if (matchMedia("(max-width: 820px)").matches)
      document.body.classList.toggle("nav-open");
    else document.body.classList.toggle("sidebar-compact");
    return;
  }
  if (busy.has(el)) return;
  busy.add(el);
  el.setAttribute("aria-busy", "true");
  try {
    await action(key, el.dataset.id || "", el);
  } catch (err) {
    toast(err.message, true);
  } finally {
    busy.delete(el);
    el.removeAttribute("aria-busy");
  }
});
document.addEventListener("submit", async (e) => {
  const f = e.target;
  if (!f.dataset.form) return;
  e.preventDefault();
  if (busy.has(f)) return;
  busy.add(f);
  const b = f.querySelector("[type=submit]"),
    label = b?.innerHTML;
  if (b) {
    b.disabled = true;
    b.innerHTML =
      '<span class="spinner-border spinner-border-sm"></span> Please wait';
  }
  try {
    if (f.dataset.form === "noc-request") {
      const account = f.dataset.account;
      const eligibility = await api(
        `lms/accounts/${encodeURIComponent(account)}/noc-eligibility/`,
        "GET",
      );
      if (!eligibility.eligible)
        throw new Error(
          eligibility.settlement_requires_separate_review
            ? "Settlement closures require separately approved settlement documentation."
            : "This account is not eligible for NOC issuance yet.",
        );
      const data = Object.fromEntries(new FormData(f));
      await api(
        `lms/accounts/${encodeURIComponent(account)}/noc-request/`,
        "POST",
        { remarks: data.remarks || "" },
      );
      closeModal();
      toast("NOC request submitted for finance and approval review.");
      await loadClosureData();
    } else if (f.dataset.form === "foreclosure-request") {
      const data = Object.fromEntries(new FormData(f));
      await api("lms/foreclosure/request/", "POST", data);
      closeModal();
      toast("Foreclosure request submitted.");
      await loadClosureData();
    } else if (f.id === "branch-directory-search") {
      const data = new FormData(f);
      S.branchDirectoryFilters = {
        state_id: data.get("state_id") || "",
        district_id: data.get("district_id") || "",
        city_id: data.get("city_id") || "",
        search: data.get("search") || "",
      };
      S.branchDirectorySelection = "";
      await loadBranchDirectory();
    } else if (f.id === "branch-directory-assignment") {
      await assignBranchManager(f);
    } else if (f.id === "branch-directory-import") {
      branchDirectoryImportFile = new FormData(f).get("file");
      await submitBranchDirectoryImport(branchDirectoryImportFile);
    } else {
      await submit(f);
    }
  } catch (err) {
    const notice = f.querySelector(".form-error");
    if (notice) {
      notice.hidden = false;
      notice.textContent = err.message;
      notice.scrollIntoView({ block: "nearest" });
    } else toast(err.message, true);
  } finally {
    busy.delete(f);
    if (b?.isConnected) {
      b.disabled = false;
      b.innerHTML = label;
      icons();
    }
  }
});
document.addEventListener("input", (e) => {
  const el = e.target;
  if (el.id === "list-search") {
    S.q = el.value;
    S.pageNo = 0;
    render();
  }
  if (el.dataset.calc) {
    const slider = document.querySelector(`[data-slider="${el.dataset.calc}"]`);
    if (slider) slider.value = el.value;
    updateCalculator();
  }
  if (el.dataset.slider) {
    $("#" + el.dataset.slider).value = el.value;
    updateCalculator();
  }
  dialogInput(el);
});
document.addEventListener("change", async (e) => {
  const el = e.target;
  if (el.dataset.advanceAccount) {
    S.advanceEMIAccount = el.value;
    S.advanceEMISelected = [];
    S.advanceEMICalculation = null;
    try {
      const schedule = await api(
        `advance-emi/schedule/${encodeURIComponent(el.value)}/`,
      );
      S.advanceEMISchedule = schedule.results || [];
      render();
    } catch (error) {
      toast(error.message, true);
    }
    return;
  }
  if (el.dataset.advanceInstallment) {
    S.advanceEMISelected = Array.from(
      document.querySelectorAll("[data-advance-installment]:checked"),
    ).map((item) => Number(item.dataset.advanceInstallment));
    S.advanceEMICalculation = null;
    render();
    return;
  }
  if (el.dataset.advanceCount) {
    const count = Number(el.value);
    if (count > 0) {
      S.advanceEMISelected = S.advanceEMISchedule
        .filter((item) => item.eligible)
        .slice(0, count)
        .map((item) => Number(item.installment_number));
      S.advanceEMICalculation = null;
      render();
    }
    return;
  }
  if (el.dataset.branchDashboardFilter) {
    const filters = S.branchDashboardFilters;
    const field = el.dataset.branchDashboardFilter;
    filters[field] = el.value;
    if (field === "period") {
      if (el.value === "custom") {
        filters.start = "";
        filters.end = "";
        render();
        return;
      }
      filters.start = "";
      filters.end = "";
    }
    if (
      filters.period === "custom" &&
      (!filters.start || !filters.end)
    ) {
      render();
      return;
    }
    try {
      await loadBranchDashboard();
    } catch (error) {
      toast(error.message, true);
    }
    return;
  }
  if (el.dataset.branchDirectoryFilter) {
    const filters = S.branchDirectoryFilters;
    if (el.dataset.branchDirectoryFilter === "state") {
      filters.state_id = el.value;
      filters.district_id = "";
      filters.city_id = "";
    } else if (el.dataset.branchDirectoryFilter === "district") {
      filters.district_id = el.value;
      filters.city_id = "";
    } else if (el.dataset.branchDirectoryFilter === "city") {
      filters.city_id = el.value;
    } else {
      filters[el.dataset.branchDirectoryFilter] = el.value;
    }
    S.branchDirectorySelection = "";
    await loadBranchDirectory();
    return;
  }
  if (el.dataset.setting) {
    S[el.dataset.setting] = el.value;
    S.pageNo = 0;
    render();
  }
  try {
    await dialogChange(el);
  } catch (err) {
    toast(err.message, true);
  }
});
function hover(e) {
  const hit = e.target.closest("[data-month]"),
    out = $("#chart-readout");
  if (hit && out)
    out.textContent =
      hit.dataset.month + " · " + hit.dataset.home + " / " + hit.dataset.card;
}
document.addEventListener("mouseover", hover);
document.addEventListener("focusin", hover);
document.addEventListener("mouseout", (e) => {
  if (e.target.closest("[data-month]") && $("#chart-readout"))
    $("#chart-readout").textContent = "";
});
document.addEventListener("keydown", (e) => {
  const otp = e.target.closest?.("[data-otp-digit]");
  if (otp) {
    const digits = Array.from(document.querySelectorAll("[data-otp-digit]"));
    const index = Number(otp.dataset.otpDigit);
    if (e.key === "Backspace" && !otp.value && index > 0) {
      digits[index - 1].focus();
    } else if (e.key === "ArrowLeft" && index > 0) {
      digits[index - 1].focus();
    } else if (e.key === "ArrowRight" && index < digits.length - 1) {
      digits[index + 1].focus();
    }
  }
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && S.data) {
    e.preventDefault();
    action("search");
  }
  if (e.key === "Escape") document.body.classList.remove("nav-open");
});
document.addEventListener("paste", (e) => {
  const first = e.target.closest?.("[data-otp-digit]");
  if (!first) return;
  const pasted = e.clipboardData?.getData("text")?.replace(/\D/g, "").slice(0, 6);
  if (!pasted) return;
  e.preventDefault();
  const digits = Array.from(document.querySelectorAll("[data-otp-digit]"));
  pasted.split("").forEach((digit, index) => {
    digits[index].value = digit;
  });
  digits[Math.min(pasted.length, digits.length) - 1]?.focus();
});
async function start() {
  icons();
  S.page = getPage();
  const portalRoute = {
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
  const portalPrefix = Object.keys(portalRoute).find((prefix) =>
    location.pathname.startsWith(prefix),
  );
  const isPortalRegistration = /\/register\/?$/.test(location.pathname);
  S.portalContext = portalPrefix === "/finance-audit"
    ? "finance_audit"
    : "lending";
  if (portalPrefix) {
    if (
      !isPortalRegistration &&
      await refreshAccess()
    ) {
      await reload();
      if (
        S.portalContext === "finance_audit" &&
        !allowed("Finance & Audit Dashboard")
      ) {
        S.access = "";
        signInPage();
        showAuth("login", "finance_audit");
        return;
      }
      if (S.portalContext === "finance_audit")
        S.page = "Finance & Audit Dashboard";
      if (
        portalPrefix === "/finance-manager" &&
        S.data?.role !== "Finance Manager"
      ) {
        S.access = "";
        signInPage();
        showAuth("login", "finance_manager");
        return;
      }
      render();
      loadFinanceAuditData();
      loadCustomerAdvanceEMIData();
      loadCustomerEMIData();
      loadClosureData();
    } else {
      signInPage();
      const invitation = new URLSearchParams(location.hash.slice(1)).get("invite");
      showAuth(
        isPortalRegistration
          ? portalPrefix === "/finance-audit" && invitation
            ? "invite-accept"
            : "register"
          : "login",
        portalRoute[portalPrefix],
      );
    }
    return;
  }
  try {
    if (await refreshAccess()) await reload();
    else await api("auth/demo/", "POST", {});
    if (!allowed(S.page)) S.page = "Dashboard";
    render();
    loadCustomerAdvanceEMIData();
    loadCustomerEMIData();
    loadClosureData();
  } catch (err) {
    signInPage();
    if (!String(err.message).includes("disabled")) toast(err.message, true);
  }
  setInterval(async () => {
    if (
      !loading &&
      S.data &&
      document.visibilityState === "visible" &&
      !$("#work-modal").classList.contains("show") &&
      !document.activeElement?.matches("input,textarea,select")
    ) {
      loading = true;
      try {
        await reload();
        await loadSalesData();
        await loadBranchData();
      } catch {
        /* Keep the last successful snapshot while reconnecting. */
      } finally {
        loading = false;
      }
    }
  }, 20000);
}
start();
