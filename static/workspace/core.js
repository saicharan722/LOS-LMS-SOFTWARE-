/* Shared vanilla-JS UI primitives. JWT access tokens live only in this module's memory. */
export const S = {
  data: null,
  access: "",
  profilePictureUrl: "",
  portalContext: "lending",
  page: "Dashboard",
  period: "6",
  tab: "",
  q: "",
  filter: "All statuses",
  sort: "Newest first",
  pageNo: 0,
  chartSeries: "Both products",
  modal: null,
  activeReport: "applications",
  reportFrom: "",
  reportTo: "",
  reportBranch: "All branches",
  lenderTypes: [],
  lenderOffers: [],
  lenderOfferSearch: null,
  logoutRole: "",
  salesDashboard: null,
  salesLeads: [],
  salesDealers: [],
  salesTargets: null,
  collectionDashboard: null,
  collectionCustomers: [],
  collectionEMI: [],
  collectionOverdue: [],
  collectionAssignments: [],
  collectionFollowups: [],
  collectionVisits: [],
  collectionTargets: [],
  collectionEscalations: [],
  branchDashboard: null,
  branchDashboardFilters: {
    period: "30d",
    start: "",
    end: "",
    status: "",
    employee: "",
    dealer: "",
    vehicle_category: "",
  },
  branchProfile: [],
  branchEmployees: [],
  branchCustomers: [],
  branchApplications: [],
  branchSales: null,
  branchDisbursements: [],
  branchDisbursementCases: [],
  financeDisbursements: [],
  financeAuditDashboard: null,
  financeAuditDisbursements: [],
  financeAuditCollections: null,
  financeAuditRegistrations: [],
  advanceEMILoans: [],
  advanceEMIAccount: "",
  advanceEMISchedule: [],
  advanceEMISelected: [],
  advanceEMIHistory: [],
  advanceEMICalculation: null,
  customerEMISchedules: [],
  customerEMIPayments: [],
  financeAdvanceEMITransactions: [],
  financeAdvanceEMIReconciliation: null,
  advanceEMIAuditLogs: [],
  closureLoans: [],
  foreclosureRequests: [],
  financeForeclosureRequests: [],
  financeSettlements: [],
  financeAuditFilters: { date_from: "", date_to: "", branch: "" },
  financeDemoDisbursements: [],
  financeDemoPayments: [],
  financeDemoHistory: [],
  financeDemoMetrics: {},
  financeDemoCentralAccounts: [],
  financeDemoFilters: {
    date_from: "",
    date_to: "",
    branch: "",
    dealer: "",
    status: "",
  },
  adminDisbursementCases: [],
  branchFinanceActivity: [],
  branchCollections: null,
  branchEscalations: [],
  branchDirectory: [],
  branchDirectoryStates: [],
  branchDirectoryDistricts: [],
  branchDirectoryCities: [],
  branchDirectoryManagers: [],
  branchDirectoryDashboard: null,
  branchDirectorySelection: "",
  branchDirectoryFilters: {
    state_id: "",
    district_id: "",
    city_id: "",
    search: "",
  },
  branchDirectoryImportPreview: null,
};
let refreshing = null,
  revision = 0;
export const $ = (sel, root = document) => root.querySelector(sel);
export const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
export const ic = (name, size = 17) =>
  `<i data-lucide="${esc(name)}" style="width:${size}px;height:${size}px" aria-hidden="true"></i>`;
export function icons() {
  window.lucide?.createIcons({ attrs: { "stroke-width": "1.7" } });
}
export const money = (n) =>
  "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 });
export const compact = (n) =>
  n >= 1e7
    ? "₹" + (n / 1e7).toFixed(2) + " Cr"
    : n >= 1e5
      ? "₹" + (n / 1e5).toFixed(2) + " L"
      : money(n);
export const fmtDate = (s, long = false) =>
  s
    ? new Date(s).toLocaleDateString("en-GB", {
        day: "numeric",
        month: long ? "long" : "short",
        year: "numeric",
      })
    : "—";
export const iso = (d = new Date()) => new Date(d).toISOString().slice(0, 10);
export const emi = (a, r, t) =>
  !t
    ? 0
    : Math.round(r ? (a * (r / 1200)) / (1 - (1 + r / 1200) ** -t) : a / t);
export const initials = (n) =>
  String(n || "LD")
    .split(/\s+/)
    .slice(0, 2)
    .map((x) => x[0])
    .join("")
    .toUpperCase();
export const statusTone = (s) =>
  /reject|overdue|exception|re-upload|inactive|high risk/i.test(s)
    ? "red"
    : /pending|review|assess|awaiting|returned|unmatched|moderate|medium/i.test(
          s,
        )
      ? "amber"
      : /approved|active|accepted|verified|matched|posted|successful|low|disbursed|sanctioned|repaid|completed|published|resolved/i.test(
            s,
          )
        ? "mint"
        : "blue";
export const badge = (s, t) =>
  `<span class="state-badge ${esc(t || statusTone(s))}"><i></i>${esc(s)}</span>`;
export const pillIcon = (icon, tone = "blue", size = 18) =>
  `<span class="icon-tile ${tone}">${ic(icon, size)}</span>`;
export const actBtn = (
  name,
  label,
  icon = "",
  id = "",
  cls = "btn-lightline",
) =>
  `<button type="button" class="action-btn ${cls}" data-act="${esc(name)}" data-id="${esc(id)}">${icon ? ic(icon, 15) : ""}${esc(label)}</button>`;
export const navBtn = (page, label = page, icon = "arrow-right") =>
  `<button class="inline-link" data-nav="${esc(page)}">${esc(label)}${ic(icon, 13)}</button>`;
export const field = (l, input, h = "") =>
  `<label class="form-field"><span>${esc(l)}</span>${input}${h ? `<small>${esc(h)}</small>` : ""}</label>`;
export const inp = (name, val = "", type = "text", extra = "") =>
  `<input class="form-control" name="${esc(name)}" type="${esc(type)}" value="${esc(val)}" ${extra}>`;
export const options = (list, v = "") =>
  list
    .map((item) => {
      const [value, text] = Array.isArray(item) ? item : [item, item];
      return `<option value="${esc(value)}" ${String(v) === String(value) ? "selected" : ""}>${esc(text)}</option>`;
    })
    .join("");
export const select = (name, list, v = "", attrs = "") =>
  `<select class="form-select" name="${esc(name)}" ${attrs}>${options(list, v)}</select>`;
export const textarea = (name, val = "", min = 0, rows = 3) =>
  `<textarea class="form-control" name="${esc(name)}" rows="${rows}" maxlength="3000" ${min ? `required minlength="${min}"` : ""}>${esc(val)}</textarea>`;
export const check = (name, label, on = false, required = false) =>
  `<label class="check-field"><input type="checkbox" name="${esc(name)}" ${on ? "checked" : ""} ${required ? "required" : ""}><span>${esc(label)}</span></label>`;
export const note = (text, icon = "info", tone = "") =>
  `<div class="info-note ${tone}">${ic(icon, 16)}<span>${esc(text)}</span></div>`;
export const facts = (rows) =>
  `<dl class="fact-list">${rows.map(([l, v]) => `<div><dt>${esc(l)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
export const empty = (title, sub = "") =>
  `<div class="empty-block">${pillIcon("folder-open", "blue", 23)}<h3>${esc(title)}</h3><p>${esc(sub)}</p></div>`;
export const form = (id, body, submit = "Save changes", cls = "", extra = "") =>
  `<form data-form="${esc(id)}" class="${esc(cls)}" ${extra}>${body}<div class="form-error" role="alert" hidden></div><div class="form-actions"><button type="button" class="action-btn btn-lightline" data-bs-dismiss="modal">Close</button><button class="action-btn btn-navy" type="submit">${esc(submit)}${ic("arrow-right", 14)}</button></div></form>`;
export const owner = (id) =>
  S.data?.profiles.find((p) => p.id === id)?.name || "Customer";
export const byId = (key, id) => S.data?.[key]?.find((x) => x.id === id);
export const pageTitle = (title, sub, actions = "", kicker = "") =>
  `<div class="page-heading"><div>${kicker ? `<div class="eyebrow">${esc(kicker)}</div>` : ""}<h1>${esc(title)}</h1><p>${esc(sub)}</p></div><div class="heading-actions">${actions}</div></div>`;
export function toast(text, error = false) {
  const el = document.createElement("div");
  el.className = "app-toast " + (error ? "error" : "");
  el.setAttribute("role", "status");
  el.innerHTML =
    ic(error ? "circle-alert" : "circle-check", 18) +
    `<span>${esc(text)}</span>`;
  $("#toast-stack").append(el);
  icons();
  setTimeout(() => el.remove(), 5200);
}
export function modal(title, body, kicker = "POTLA FINANCE SOLUTIONS", wide = false) {
  $("#modal-title").textContent = title;
  $("#modal-kicker").textContent = kicker;
  $("#modal-body").innerHTML = body;
  $("#modal-body").scrollTop = 0;
  $("#work-modal .modal-dialog").classList.toggle("modal-lg", wide);
  S.modal = bootstrap.Modal.getOrCreateInstance($("#work-modal"));
  S.modal.show();
  icons();
}
export function closeModal() {
  S.modal?.hide();
}
export function setData(d) {
  if (!d) return;
  if (
    S.data &&
    (S.data.me.id !== d.me.id || S.data.displayRole !== d.displayRole)
  )
    S.accessEvents = null;
  S.data = d;
  window.dispatchEvent(new Event("lendora:update"));
}
export function csrf() {
  return (
    document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)?.[1] ||
    document.querySelector("[name=csrfmiddlewaretoken]")?.value ||
    ""
  );
}
async function raw(path, opts = {}) {
  const body =
    opts.body instanceof FormData
      ? opts.body
      : opts.body
        ? JSON.stringify(opts.body)
        : undefined;
  const endpoint = path.startsWith("/api/") ? path : "/api/v1/" + path;
  return fetch(endpoint, {
    method: opts.method || "GET",
    credentials: "same-origin",
    cache: "no-store",
    headers: {
      ...(body && !(body instanceof FormData)
        ? { "Content-Type": "application/json" }
        : {}),
      "X-CSRFToken": csrf(),
      ...(S.access ? { Authorization: "Bearer " + S.access } : {}),
    },
    body,
    signal: opts.signal,
  });
}
export async function refreshAccess() {
  if (refreshing) return refreshing;
  refreshing = (async () => {
    const res = await raw("auth/refresh/", { method: "POST", body: {} });
    if (!res.ok) {
      S.access = "";
      return false;
    }
    const json = await res.json();
    S.access = json.access;
    return true;
  })().finally(() => (refreshing = null));
  return refreshing;
}
export async function api(path, method = "GET", body = null, opts = {}) {
  let res = await raw(path, { method, body });
  if (
    res.status === 401 &&
    !path.startsWith("auth/") &&
    (await refreshAccess())
  )
    res = await raw(path, { method, body });
  if (!res.ok) {
    let j = {};
    try {
      j = await res.json();
    } catch {}
    if (res.status === 401 && !path.startsWith("auth/"))
      window.dispatchEvent(new Event("lendora:expired"));
    throw new Error(
      j.error || j.detail || "This request could not be completed.",
    );
  }
  if (opts.blob) return res.blob();
  const j = await res.json();
  if (j.error) throw new Error(j.error);
  if (j.access) S.access = j.access;
  if (j.data && !opts.silent) {
    revision++;
    setData(j.data);
  }
  return j;
}
export async function reload() {
  const at = revision;
  const j = await api("workspace/", "GET", null, { silent: true });
  if (revision === at) setData(j.data);
}
export async function download(path, name) {
  const blob = await api(path, "GET", null, { blob: true }),
    a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
export const person = (name, sub = "", seed = 0) =>
  `<span class="person-cell"><b class="initials c${(seed % 5) + 1}">${esc(initials(name))}</b><span><strong>${esc(name)}</strong><small>${esc(sub)}</small></span></span>`;
export const cell = (a, b = "") =>
  `<span class="cell-lines"><strong>${esc(a)}</strong>${b ? `<small>${esc(b)}</small>` : ""}</span>`;
export const table = (heads, rows, none = "No matching records") =>
  rows.length
    ? `<div class="table-responsive"><table class="table data-grid"><thead><tr>${heads.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
    : empty(none, "Try a different filter or add a new record.");
export const periods = () =>
  `<div class="time-select">${ic("calendar-days", 12)}<select aria-label="Dashboard period" data-setting="period">${options(
    [
      ["3", "Last 3 months"],
      ["6", "Last 6 months"],
      ["12", "Last 12 months"],
    ],
    S.period,
  )}</select>${ic("chevron-down", 11)}</div>`;
export function chartMonthKeys(n) {
  const now = new Date();
  return Array.from(
    { length: n },
    (_, i) =>
      new Date(
        Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - n + 1 + i, 1),
      ),
  );
}
export function navigate(page) {
  if (location.hash !== "#" + encodeURIComponent(page))
    location.hash = encodeURIComponent(page);
  else window.dispatchEvent(new Event("hashchange"));
}
export const getPage = () => {
  try {
    return decodeURIComponent(location.hash.slice(1)) || "Dashboard";
  } catch {
    return "Dashboard";
  }
};
export function reportUrl(
  kind,
  id = "",
  fmt = "pdf",
  from = "",
  to = "",
  branch = "",
) {
  const q = new URLSearchParams({ format_file: fmt });
  if (id) q.set("id", id);
  if (from) q.set("from", from);
  if (to) q.set("to", to);
  if (branch) q.set("branch", branch);
  return "reports/" + kind + "/?" + q;
}
export function tabs(list, current) {
  return `<div class="workspace-tabs" role="tablist">${list.map(([key, label, count]) => `<button role="tab" aria-selected="${current === key}" data-tab="${esc(key)}" class="${current === key ? "active" : ""}">${esc(label)}${count != null ? `<b>${count}</b>` : ""}</button>`).join("")}</div>`;
}
