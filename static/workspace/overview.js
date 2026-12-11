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
  chartMonthKeys,
  periods,
  table,
  person,
  cell,
  empty,
} from "./core.js";
const sum = (a, k) => a.reduce((s, v) => s + Number(v[k] || 0), 0);
export function kpi(
  label,
  value,
  foot,
  icon,
  tone,
  page,
  points = [0, 2, 1, 4, 3, 5, 4, 7, 6, 9],
) {
  const width = 74,
    height = 28,
    max = Math.max(...points, 1),
    min = Math.min(...points, 0);
  const coords = points
    .map(
      (v, i) =>
        `${i * (width / (points.length - 1))},${height - 3 - ((v - min) / (max - min || 1)) * (height - 7)}`,
    )
    .join(" ");
  return `<button class="metric-card ${tone}" data-nav="${esc(page)}"><div class="metric-label">${pillIcon(icon, tone, 16)}<span>${esc(label)}</span></div><div class="metric-number"><strong>${esc(value)}</strong><svg class="mini-line" viewBox="0 0 ${width} ${height}" aria-hidden="true"><polygon points="0,${height} ${coords} ${width},${height}" fill="currentColor" opacity=".07"/><polyline points="${coords}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"/></svg></div><small>${esc(foot)}</small></button>`;
}
export function trend(d, customer = false) {
  const n = +S.period,
    months = chartMonthKeys(n);
  const data = months.map((m) => {
    const key = m.toISOString().slice(0, 7),
      items = customer
        ? d.payments.filter((p) => p.date.startsWith(key))
        : d.applications.filter((a) => a.date.startsWith(key));
    return {
      label: m.toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" }),
      home: customer
        ? sum(items, "principal")
        : items.filter((a) => a.category === "POTLA Auto Loan").length,
      card: customer
        ? sum(items, "interest")
        : 0,
    };
  });
  const max = Math.max(4, ...data.flatMap((v) => [v.home, v.card]));
  const ceiling = customer
    ? Math.ceil(max / 5000) * 5000
    : Math.ceil(max / 4) * 4;
  const w = 620,
    h = 130,
    l = 36,
    r = 18,
    top = 9,
    bt = 107,
    dx = (w - l - r) / (n - 1);
  const xy = (k) =>
    data.map((v, i) => [l + i * dx, bt - (v[k] / ceiling) * (bt - top)]);
  const path = (pts) =>
    pts
      .map(([x, y], i) =>
        i
          ? `C ${pts[i - 1][0] + dx * 0.43} ${pts[i - 1][1]}, ${x - dx * 0.43} ${y}, ${x} ${y}`
          : `M ${x} ${y}`,
      )
      .join(" ");
  const line = (k, color, fill) => {
    const p = xy(k),
      s = path(p);
    return `<path d="${s} L ${p.at(-1)[0]} ${bt} L ${l} ${bt} Z" fill="url(#${fill})"/><path d="${s}" fill="none" stroke="${color}" stroke-width="2.6" vector-effect="non-scaling-stroke"/>${p.map(([x, y], i) => `<circle cx="${x}" cy="${y}" r="3.1" fill="white" stroke="${color}" stroke-width="1.9"/>`).join("")}`;
  };
  const home = S.chartSeries !== "No legacy",
    card = S.chartSeries !== "Auto only";
  return `<section class="panel trend-panel"><div class="panel-heading"><div><h2>${customer ? "Repayment activity" : "Application trends"}</h2><p>${customer ? "Principal and interest paid over time" : "Monthly POTLA Auto Loan application volume"}</p></div>${periods()}</div><div class="chart-legend"><button data-series="Auto only" class="${home ? "" : "muted-series"}"><i></i>${customer ? "Principal" : "POTLA Auto Loan"}</button><button data-series="No legacy" class="${card ? "" : "muted-series"}"><i></i>${customer ? "Interest" : "Legacy products"}</button><span id="chart-readout"></span></div><div class="trend-plot"><svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="${customer ? "Repayment" : "Application"} trend for the last ${n} months"><defs><linearGradient id="homefill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8aa6c7" stop-opacity=".24"/><stop offset="1" stop-color="#8aa6c7" stop-opacity=".02"/></linearGradient><linearGradient id="cardfill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#eeb28a" stop-opacity=".2"/><stop offset="1" stop-color="#eeb28a" stop-opacity="0"/></linearGradient></defs>${[
    0, 1, 2, 3, 4,
  ]
    .map((i) => {
      const y = bt - ((bt - top) * i) / 4;
      return `<line x1="${l}" y1="${y}" x2="${w - r}" y2="${y}" stroke="#e5eaf0" stroke-dasharray="3 3"/><text x="${l - 10}" y="${y + 3}" text-anchor="end">${customer ? ((ceiling * i) / 4 / 1000).toFixed(0) + "k" : (ceiling * i) / 4}</text>`;
    })
    .join(
      "",
    )}${card ? line("card", "#e3a16d", "cardfill") : ""}${home ? line("home", "#3f6895", "homefill") : ""}${data.map((v, i) => `<text x="${l + i * dx}" y="126" text-anchor="middle">${esc(v.label)}</text><rect class="chart-hit" data-month="${esc(v.label)}" data-home="${v.home}" data-card="${v.card}" tabindex="0" x="${l + i * dx - dx * 0.35}" y="0" width="${dx * 0.7}" height="${bt + 2}" fill="transparent"><title>${v.label}: ${v.home} / ${v.card}</title></rect>`).join("")}</svg></div></section>`;
}
function distribution(d) {
  const active = d.applications.filter((a) => a.stage === "Disbursed"),
    total = sum(active, "outstanding"),
    home = sum(
      active.filter((a) => a.category === "POTLA Auto Loan"),
      "outstanding",
    ),
    pct = total ? Math.round((home / total) * 100) : 0;
  const credit = total - home;
  return `<section class="panel distribution"><div class="panel-heading"><div><h2>Portfolio mix</h2><p>Outstanding balance by product</p></div><button class="subtle-icon" data-nav="Loan accounts" aria-label="View loan portfolio">${ic("arrow-up-right", 15)}</button></div><div class="donut-layout"><button class="ring-chart" data-nav="Loan accounts" aria-label="View the ${esc(compact(total))} portfolio" style="--portion:${pct}%"><span><small>Portfolio value</small><strong>${esc(compact(total))}</strong></span></button><div class="ring-legend"><div><i></i><span>POTLA Auto Loan<strong>${pct}%</strong></span></div><div><i></i><span>Other active products<strong>${total ? 100 - pct : 0}%</strong></span></div></div></div><div class="mix-footer">${ic("layers-3", 13)} ${active.length} active loan accounts ${navBtn("Loan accounts", "View portfolio")}</div></section>`;
}
function hero(d) {
  const customer = d.role === "Customer",
    finance = d.role === "Finance Manager";
  const balance = sum(
    d.applications.filter((a) => a.stage === "Disbursed"),
    "outstanding",
  );
  return `<section class="overview-hero"><div class="hero-content"><div class="hero-eyebrow"><span></span>${customer ? "YOUR LENDING JOURNEY" : finance ? "FINANCE WORKSPACE" : "LENDING OPERATIONS"}</div><h2>${customer ? "A clear view of your loans." : finance ? "Your portfolio, in balance." : "One workspace. Every loan."}</h2><p><span class="hero-desktop-text">${customer ? "Your applications, accounts, and repayments. All in one place." : finance ? "Manage accepted sanctions, collections, and bank settlements." : "From application to repayment, manage the full lending journey."}</span><span class="hero-mobile-text">Applications and repayments, together.</span></p><div class="hero-cta">${customer ? actBtn("apply", "Apply for a loan", "plus", "", "btn-navy") : finance ? `<button class="action-btn btn-navy" data-nav="Disbursements">${ic("landmark", 14)}Disbursement desk${ic("arrow-right", 13)}</button>` : `<button class="action-btn btn-navy" data-nav="Applications">View applications${ic("arrow-right", 14)}</button>`}${customer ? navBtn("Loan products", "Explore products", "arrow-up-right") : navBtn("Reports", "Explore reports", "arrow-up-right")}</div></div><div class="hero-illustration"><img src="/assets/media/lending-estate.webp" alt="Architectural model of a contemporary home with navy roofs and landscaped trees"></div><span class="hero-tag"><i></i>${customer ? "Customer banking" : "Unified LOS + LMS"}</span></section>`;
}
function applicationRows(d) {
  return d.applications
    .slice()
    .sort((a, b) => b.date.localeCompare(a.date))
    .slice(0, 5)
    .map((a, i) => [
      person(owner(a.owner), a.id, i),
      `<span class="product-cell">${ic("car-front", 15)}${esc(a.product.replace(" Loan", ""))}</span>`,
      `<strong class="amount">${money(a.amount)}</strong>`,
      fmtDate(a.date),
      badge(a.stage),
      `<button class="row-arrow" data-act="loan" data-id="${esc(a.id)}" aria-label="View ${esc(a.id)}">${ic("arrow-up-right", 15)}</button>`,
    ]);
}
function customerBlock(d) {
  const a =
      d.applications.find(
        (a) => !["Disbursed", "Rejected", "Repaid"].includes(a.stage),
      ) || d.applications[0],
    next = d.applications
      .filter((a) => a.stage === "Disbursed")
      .sort((a, b) => a.due.localeCompare(b.due))[0];
  return `<div class="insights-grid customer-insights"><section class="panel"><div class="panel-heading"><h2>Application tracker</h2>${navBtn("Applications", "View all")}</div>${
    a
      ? `<button class="tracked" data-act="loan" data-id="${esc(a.id)}">${pillIcon("house", "blue", 19)}${cell(a.product, a.id + " · " + money(a.amount))}${badge(a.stage)}</button><div class="workflow-track">${[
          "Submitted",
          "Documents",
          "Credit review",
          "Approval",
        ]
          .map((l, i) => {
            const n = [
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
              ].indexOf(a.stage),
              at = n < 1 ? 0 : n < 3 ? 1 : n < 6 ? 2 : 3;
            return `<span class="${i < at ? "done" : i === at ? "now" : ""}"><i>${i < at ? ic("check", 10) : ""}</i><strong>${l}</strong></span>`;
          })
          .join("")}</div>`
      : empty(
          "Your lending journey starts here",
          "Apply for a loan to track its progress.",
        )
  }</section><section class="upcoming-card"><div class="upcoming-title">${ic("calendar-days", 18)}Upcoming EMI</div>${next ? `<h2>${money(Math.min(next.emi, next.outstanding + Math.round((next.outstanding * next.rate) / 1200)))}</h2><p>${esc(next.product)} · ${fmtDate(next.due)}</p><div>${actBtn("pay", "Pay instalment", "wallet", next.id, "btn-white")}${actBtn("schedule", "View schedule", "calendar-days", next.id, "btn-clear")}</div>` : "<p>No repayments scheduled.</p>"}</section></div>`;
}
export function overview() {
  const d = S.data,
    as = d.applications,
    active = as.filter((a) => a.stage === "Disbursed"),
    pending = as.filter(
      (a) =>
        ![
          "Disbursed",
          "Repaid",
          "Rejected",
          "Approved",
          "Sanctioned",
          "Accepted",
        ].includes(a.stage),
    ),
    customer = d.role === "Customer",
    finance = d.role === "Finance Manager",
    total = sum(active, "outstanding"),
    month = iso().slice(0, 7),
    pay = d.payments.filter((p) => p.date.startsWith(month)),
    newApps = as.filter((a) => a.date.startsWith(month)),
    keys = chartMonthKeys(8).map((d) => d.toISOString().slice(0, 7));
  const aTrend = keys.map((k) => as.filter((a) => a.date.startsWith(k)).length),
    pTrend = keys.map((k) =>
      sum(
        d.payments.filter((p) => p.date.startsWith(k)),
        "amount",
      ),
    );
  const metrics = customer
    ? [
        kpi(
          "Total applications",
          String(as.length).padStart(2, "0"),
          pending.length + " currently in review",
          "files",
          "blue",
          "Applications",
          aTrend,
        ),
        kpi(
          "Active loans",
          String(active.length).padStart(2, "0"),
          "Across your loan accounts",
          "layers-3",
          "mint",
          "Loan accounts",
        ),
        kpi(
          "Outstanding balance",
          money(total),
          "Remaining loan principal",
          "wallet",
          "amber",
          "Loan accounts",
        ),
        kpi(
          "Total EMI paid",
          money(sum(d.payments, "amount")),
          d.payments.length + " successful payments",
          "indian-rupee",
          "lavender",
          "Payments",
          pTrend,
        ),
      ]
    : [
        kpi(
          "Total applications",
          String(as.length).padStart(2, "0"),
          newApps.length + " applications this month",
          "files",
          "blue",
          "Applications",
          aTrend,
        ),
        kpi(
          "Active loan accounts",
          String(active.length).padStart(2, "0"),
          "Disbursed and servicing",
          "layers-3",
          "mint",
          "Loan accounts",
        ),
        kpi(
          "Outstanding portfolio",
          compact(total),
          "Total remaining principal",
          "wallet",
          "amber",
          "Loan accounts",
        ),
        kpi(
          "EMI collections",
          compact(sum(d.payments, "amount")),
          pay.length + " receipts this month",
          "arrow-down-left",
          "lavender",
          "Payments",
          pTrend,
        ),
      ];
  return (
    pageTitle(
      customer
        ? "Welcome back, " + d.me.name.split(" ")[0]
        : finance
          ? "Finance overview"
          : "Workspace overview",
      customer
        ? "Here’s your financial overview at a glance."
        : `Welcome back, ${esc(d.me.name.split(" ")[0])}. Here’s your lending portfolio at a glance.`,
      `<span class="date-chip">${ic("calendar-days", 14)}${new Date().toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" })}</span>`,
    ) +
    hero(d) +
    `<div class="section-label"><h2>Portfolio snapshot</h2><span><i></i>Live overview</span></div><div class="metrics-grid">${metrics.join("")}</div>` +
    (customer
      ? customerBlock(d)
      : `<div class="insights-grid">${trend(d)}${distribution(d)}</div>`) +
    `<section class="panel recent-panel"><div class="panel-heading"><div><h2>${customer ? "Recent payments" : "Recent applications"}</h2><p>${customer ? "Your latest instalment receipts" : "Latest activity across your origination pipeline"}</p></div>${navBtn(customer ? "Payments" : "Applications", customer ? "All payments" : "View all applications")}</div>${
      customer
        ? table(
            ["Transaction", "Loan account", "Payment date", "Amount", "Status"],
            d.payments
              .slice(0, 4)
              .map((p) => [
                cell("EMI payment", p.product),
                esc(p.app),
                fmtDate(p.date),
                money(p.amount),
                badge(p.status),
              ]),
          )
        : table(
            [
              "Borrower",
              "Loan product",
              "Requested amount",
              "Submitted",
              "Status",
              "",
            ],
            applicationRows(d),
          )
    }</section>` +
    (customer
      ? `<div class="insights-grid">${trend(d, true)}<section class="panel statement-promo">${pillIcon("notebook-tabs", "blue", 22)}<small class="eyebrow">ACCOUNT SERVICES</small><h2>Your loan statements</h2><p>Review principal, interest, and every recorded repayment.</p>${navBtn("Statements", "View statements")}</section></div>`
      : "")
  );
}
