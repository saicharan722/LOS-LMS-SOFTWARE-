# Potla LOS & LMS — integrated automobile loan origination and management

A standalone **Python / Django 5.2 / Django REST Framework / Simple JWT** application. The frontend is **server-rendered Django HTML templates, CSS, vanilla JavaScript ES modules, and Bootstrap 5.3**. There is no React application, TypeScript compilation, npm installation, or Node.js server in this distribution.

## Run locally

Python 3.11 or newer is recommended. Extract the ZIP and open a terminal in `lendora-los-lms`.

```sh
python -m venv .venv
# macOS / Linux:
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py check
python manage.py test lending
python manage.py runserver
```

## Windows CMD installation

```bat
python -m venv .venv
.venv\Scripts\activate.bat
pip install -r requirements.txt
python manage.py migrate
python manage.py check
python manage.py test lending
python manage.py runserver
```

Visit **http://127.0.0.1:8000/**. The local installation uses SQLite unless `DATABASE_URL` is set. Use PostgreSQL for concurrent financial workloads. All fonts, icons, Bootstrap, dashboard visuals and JavaScript modules are included locally. A demonstration workspace is created only when the demo endpoint is requested. Demo borrowers, balances and decisions are fictional.

## A single LOS + LMS lifecycle

1. Open the sidebar **Workspace** selector and choose **Customer portal**. A newly opened demo starts on the institution-wide Administration dashboard.
2. Explore the nine **Loan products**, compare terms, and complete the three-step loan application. Save the generated reference. Upload identity, address and financial evidence in **Documents**.
3. Switch to **Loan Officer**. Review records and verify files, add remarks, request missing documents, assign priority, and advance the application. The final officer step forwards a recommendation to the credit manager; officers cannot approve their own recommendation.
4. As **Credit Manager**, open the review desk, inspect the DTI/LTV/credit-score assessment, then approve, reject, or return the case. Approved requests receive a sanction letter with agreed principal, rate, tenure, EMI, terms and acceptance deadline.
5. As the **Customer**, download the PDF sanction and accept its terms. As **Finance Manager**, post the accepted sanction using the reference of an already settled external bank transfer. This creates the servicing account and next EMI. The system does not initiate outbound bank transfers.
6. Customers can pay a demo EMI, view schedules, download receipts or date-filtered PDF/Excel statements, raise support tickets, and track replies. Finance staff can record confirmed bank credits, follow up overdue accounts and reconcile statement entries. Duplicate postings, mismatched values, unsupported transitions, and unauthorized decisions are rejected.

Private registration is available in **Account menu → Sign in to a private account → Create an account**. Live users cannot switch roles. Demo institutions are isolated from private accounts and from each other.

## Authentication & authorization

### Portal role login and registration

The shared authentication screen provides a role dropdown for all portals:

- Customer: `/customer/login/`, `/customer/register/`
- Loan Officer: `/loan-officer/login/`, `/loan-officer/register/`
- Credit Manager: `/credit-manager/login/`, `/credit-manager/register/`
- Finance Manager: `/finance-manager/login/`, `/finance-manager/register/`
- Administrator: `/administrator/login/`, `/administrator/register/`
- Customer Support Executive: `/customer-support/login/`, `/customer-support/register/`
- Sales Officer: `/sales-officer/login/`, `/sales-officer/register/`
- Collection Manager: `/collection-manager/login/`

The backend never trusts a submitted role. Login validates the membership role and rejects wrong-portal access. Customer registration assigns the `customer` role only. Staff register for the selected employee role; authorization is enforced by server-side role capabilities, not by client-submitted role claims.

- Protected `/api/v1/` resources require `Authorization: Bearer <access JWT>`.
- Access tokens have a five-minute lifetime and are held only in JavaScript memory. No credential is written to localStorage, sessionStorage, or a URL.
- Refresh tokens are stored in HttpOnly, SameSite cookies scoped to `/api/v1/auth/`. Refresh rotates the token atomically and blacklists its predecessor. The device grant has a fixed twelve-hour maximum lifetime; refreshing does not extend that limit.
- Login, registration, OTP, demo creation and cookie-based refresh enforce Django CSRF checks. The frontend sends `X-CSRFToken` on non-GET requests. The HTML shell supplies the initial CSRF cookie.
- The JWT identifies a revocable device grant. Current membership, active status, password version, workspace ownership, and role are checked on the server; submitted role fields are never trusted.
- Logout invalidates the device grant immediately; a previously issued access token no longer authorizes a request. Recovery-key reset rotates the recovery secret, invalidates pending codes, and revokes prior password versions. Account lockout and rate limits apply.
- Optional SMTP email OTP and password-plus-OTP MFA are supported. Under mandatory MFA, code-only login is disabled and verification must finish in the browser that supplied the password. An unavailable mail provider does not bypass MFA.
- Django admin uses its separate, standard session login. The previous command API is disabled by default and is retained only for deliberate compatibility/regression testing (`LENDORA_LEGACY_API=1`). The Bootstrap application never uses it.

## Provision private staff

```sh
python manage.py create_lendora_staff --email admin@your-institution.example --name 'Institution Administrator' --role Administrator
```

The command prompts for a password. Store the one-time recovery key securely. Built-in roles are Customer, Loan Officer, Sales Officer, Credit Manager, Finance Manager, Super Administrator, System Administrator, Branch Manager, and Customer Support Executive. Administrator is the original super-administration role and remains compatible with existing records. An authorized Administrator can manage users, branches and products. Demo role switching is never a staff provisioning mechanism.

## Sales Officer portal

Sales Officers use `/sales-officer/login/` and `/sales-officer/register/`. The portal supports assigned lead capture, customer-contact history and follow-up reminders, dealer referrals, monthly targets, preliminary DTI/FOIR screening, and sales reports in Excel or PDF. Only the last four Aadhaar digits are stored in lead data; collect full KYC identifiers through institution-approved document handling.

## Collection Manager portal

Collection Manager registration is available through the dedicated Collection Manager login/register portal page. Role selection and JWT authentication determine the correct collection workspace. The collection workspace derives active accounts, EMI positions and DPD from existing disbursements, loan accounts, EMI schedules and settled payments. Additional assignment, follow-up, field-visit, target and escalation records are auditable and tenant-scoped. Collection staff cannot change sanctions, interest rates, KYC decisions or disbursement records, and payment confirmations must remain reconciled by the authorized finance process.

Converting a qualified lead creates one application in the existing LOS workspace, with the same reference visible in the Loan Officer application queue. Application status changes feed back to the salesperson's application list and notifications. Sales Officers may upload application documents, but cannot verify KYC or financial documents, change credit decisions, issue sanctions, or disburse funds. Preliminary eligibility results are advisory; the authorized credit team makes final decisions.

Sales APIs are under `/api/v1/sales/`: `dashboard/`, `leads/`, `leads/<id>/interactions/`, `leads/<id>/convert/`, `leads/<id>/prescreen/`, `targets/`, `dealers/`, and `reports/<type>/`. Every endpoint is scoped to the authenticated Sales Officer and audited.

## Branch Manager portal

The branch workspace brings together branch customers, sales leads owned by branch-assigned Sales Officers, customer and auto-loan applications, loan/credit workflow milestones, and finance disbursement, payment and reconciliation activity. New Branch Manager accounts use the active primary branch (Mumbai Central); an existing unassigned account is repaired to that branch on its first branch request. Administrators can reassign the employee to the correct branch. Records remain branch-scoped: an explicit application branch takes precedence, and the customer's profile branch is used only when the application has no branch assigned. Each portal data request reports its own failure so one unavailable secondary module does not hide successfully loaded branch data.

The Branch Manager dashboard presents live LOS/LMS metrics, application and collection trends, status and DPD distributions, credit-risk grades, employee/dealer performance, operational alerts, and recent application/activity lists. Dashboard filters are applied by the server to the authenticated branch; supported period values are `today`, `yesterday`, `7d`, `30d`, `month`, `quarter`, `year`, `all`, and `custom` (with ISO `start` and `end` dates). Optional `status`, `employee`, `dealer`, and `vehicle_category` filters are also supported. Excel/PDF dashboard exports reuse the active filters. Missing source records remain unavailable rather than being presented as estimated SLA, target, or chart values; target metrics appear only when branch targets are configured.

The **All Branches** page in the existing Branch Manager portal provides dependent State → District → City → verified outlet selectors. Andhra Pradesh and Telangana contain the ten user-configured priority districts and their supplied cities; Karnataka remains available for the existing outlet directory. Branch Managers can browse verified outlet details, while operational records remain restricted to their assigned verified branch. Head Office administrators can manage, verify, and allocate existing Branch Manager profiles through `/api/v1/admin/branches/`; location reference APIs are `/api/v1/locations/states/`, `/api/v1/locations/districts/?state_id=<id>`, and `/api/v1/locations/cities/?district_id=<id>`. Filter outlet listings with `state_id`, `district_id`, and `city_id`; the Head Office dashboard accepts the same filters and returns outlet, loan, disbursement, and collection statistics from workspace records.

To review an official CSV before importing, run:

```powershell
python manage.py fetch_varun_outlets --output data\varun_outlets.csv
python manage.py import_varun_outlets --file C:\path\to\official-outlets.csv --workspace <workspace-uuid>
```

Apply an approved preview with `--apply --approved-by <administrator-actor-id>`. Imports never delete outlets, preserve manager/lending assignments, flag blank source fields, and leave new or changed records under verification. The directory import API is `POST /api/v1/admin/branches/import/` with a multipart `file`; send `apply=true` only when an authorized administrator approves the reviewed import.

The official directory dropdowns were traversed for all four outlet types and the three configured states; the reviewed export currently contains 183 source records (87 Andhra Pradesh, 77 Telangana, and 19 Karnataka). The source does not publish an outlet code, district, or email for these records; those fields are left blank rather than inferred. These outlet records are not automatically inserted into a workspace: a Head Office administrator must preview and approve the CSV import.

## Policy & pricing governance

Use **Administration → Policy & pricing**, or open the policy desk from Credit review. An administrator or credit manager proposes a dated pricing/eligibility change, with a business reason. The maker cannot approve the change. A different authorized reviewer may approve or reject it. Approved changes take effect no earlier than the effective date; a base-version conflict requires a new proposal. Existing applications retain their snapshotted rates and fees. Publication and review produce audit records. Only the versioned REST API is enabled in normal deployments.

## Reports and finance

PDFs use ReportLab; Excel files use openpyxl. Report rows are derived server-side from the authorized actor's scope rather than data supplied by the browser. Reports cover applications, risk, active portfolio, EMI collections, documents and audit activity. Account schedules, sanction letters, customer statements and payment receipts are available as separate resources. Period totals reflect posted receipts; displayed outstanding principal is current, not a reconstructed historical balance.

Bank import headers: `bank_reference,receipt_id,amount,settled_on`. Use unique bank references, positive gross INR amounts with up to two decimals, and valid non-future ISO dates. Up to 200 records per import, 300 KB per file. Exact-value matching links one receipt to one credit. Reconciliation does not change a loan balance. Unmatched and exception entries require independent evidence and a recorded review reason.

Run `python manage.py send_emi_reminders --dry-run` to preview overdue/upcoming notices. Schedule `python manage.py send_emi_reminders` using your own daily scheduler. It excludes demo workspaces by default. These reminders are in-app; repeated runs do not duplicate a notice for the same aging milestone. There is no hidden background worker.

## Indian lender offers

POTLA includes a versioned Indian lender catalog and lender-product mapping. The demo and private workspaces seed the requested Indian banks, NBFCs and vehicle finance companies; only the provided, verified reference products are published. Missing rates and charges return "Contact lender / quotation required" rather than invented values.

Administrator workflow:

1. Create or verify a lender and lender product.
2. Create a dated interest-rate or charge version and source URL.
3. Submit the offer for approval.
4. A different authorized reviewer approves and publishes the offer.
5. Published offers become available through `/api/lenders/`, `/api/lenders/products/`, `/api/auto-loans/types/` and `/api/auto-loans/offers/search/`.

Customer offer search supports EMI, LTV, down-payment, upfront-charge and total-repayment calculations. Application consent and routing endpoints preserve referral/manual/API status and never claim lender acknowledgement unless an actual integration returns it.

## Configuration

`.env.example` documents environment variables; export them or configure your service manager. They are not automatically read from a file.

### Finance & Audit Portal — first integrated slice

The separate portal is available at `/finance-audit/login/` and `/finance-audit/register/`; the existing `/finance-manager/` portal and its lending operations remain separate. The FDA portal reuses the existing JWT authentication and workspace identity. Finance and Audit registrations remain pending until an administrator with `users.manage` approves them; approval provisions the active account and records a portal audit event. Its dashboard and read-only LOS disbursement/LMS EMI views query existing relational records, enforce assigned-branch restrictions, and label demo workspaces. Use PostgreSQL by setting `DATABASE_URL`; local evaluation falls back to SQLite.

This first slice does not yet include accounting journals, Accounts Payable/Receivable, expenses, tax, or audit assignments/findings. Those are reported as not onboarded rather than as empty financial balances.

- `DATABASE_URL`: PostgreSQL connection URL, e.g. `postgresql://USER:PASSWORD@HOST:5432/lendora`. For quick local evaluation, leave unset.
- `DJANGO_DEBUG=0`, `DJANGO_SECRET_KEY`, `JWT_SIGNING_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_ORIGINS`, and `LENDORA_SECURE_COOKIES=1` for HTTPS deployments. Set long unique secrets; do not reuse demonstration secrets. With debug disabled a secret key is mandatory.
- `LENDORA_DEMO_ENABLED=0` disables new demo creation. The app then opens the sign-in screen.
- `LENDORA_DEMO_PAYMENTS_ENABLED` enables the Finance Manager's demo-only disbursement simulator. It defaults on with local debug and off with `DJANGO_DEBUG=0`; it is restricted to demo workspaces, accepts only visibly marked SAMPLE bank details, and never calls a bank provider or writes to production finance/LMS records. Legacy failed-status applications are retryable only when every recorded provider transaction failed; processing or succeeded transactions keep them out of the demo queue. `LENDORA_DEMO_PAYMENT_OUTCOME` and `LENDORA_DEMO_PAYMENT_REFRESH_OUTCOME` accept `SUCCESS`, `FAILED`, or `PENDING` for the simulator. `LENDORA_DEMO_LMS_ENABLED=1` optionally creates accounts and schedules in separate demo-only tables; it defaults off.
- `EMAIL_HOST`/`SMTP_HOST`, `EMAIL_PORT`/`SMTP_PORT`, `EMAIL_HOST_USER`/`SMTP_USER`, `EMAIL_HOST_PASSWORD`/`SMTP_PASSWORD`, `DEFAULT_FROM_EMAIL`/`SMTP_FROM`, `EMAIL_USE_TLS`/`SMTP_TLS`, `EMAIL_USE_SSL`/`SMTP_SSL`, and `SMTP_TIMEOUT` configure customer email. `SMTP_FROM` falls back to `DEFAULT_FROM_EMAIL` and then the configured SMTP user. Confirmations are sent after loan approval, confirmed disbursement, and captured regular or advance EMI payments; demo workspaces do not send customer event emails. Configure valid SMTP credentials and a customer email address. Gmail uses an App Password, port `587`, TLS enabled, and SSL disabled. Failed event emails are recorded and can be retried with `python manage.py retry_customer_emails`; run it periodically in production. `SMTP_TEST_TO` supplies the default recipient for `python manage.py test_smtp_email`; `--recipient` can override it. `REQUIRE_EMAIL_MFA=1` enables the separate sign-in second factor.
- `PAN_LOOKUP_KEY` is required in production and must be a stable, independent random secret. It keys the non-reversible PAN lookup index; preserve it securely because it cannot be regenerated from the digest. PAN duplicate checks send an OTP to the existing account or prospect email on a match, and disclose only masked details after verification.
- Sandbox PAN KYC uses `SANDBOX_BASE_URL`, `SANDBOX_API_KEY`, `SANDBOX_API_SECRET`, `SANDBOX_API_TIMEOUT`, and `SANDBOX_API_VERSION`. Configure test credentials with `https://test-api.sandbox.co.in`; use `https://api.sandbox.co.in` only with authorized production credentials. Secrets are server-side only and are not required to start Django, but a verification request returns provider-unavailable until credentials are configured. The implemented customer endpoint is `POST /api/kyc/pan/verify/`; it requires explicit consent, name, date of birth, and a purpose of at least 20 characters. Results retain only a digest, masked PAN, selected verification signals, provider transaction ID, and audit/consent records. Run `python manage.py migrate` before enabling the endpoint. Other KYC products and staff-portal review flows require separate documented provider integrations and are not enabled by this PAN slice.
- PAN migrations backfill sales-prospect PANs into the keyed lookup index and last-four digits, then remove the plaintext PAN column. Repeated prospect records are retained for authorized review; they are not silently merged or treated as registered customer accounts.
- Optional Razorpay hosted EMI checkout: `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`. Subscribe the HTTPS `/api/payments/webhook` endpoint to captured-payment events. The server checks the signature, provider order, currency, exact amount, and captured status; repeated events do not post twice. No real charge is executed by tests. Bank mandates, refunds, disputes and outbound payments require the institution's own integrations.

## Deployment

Copy `.env.example` to `.env` for local Windows development and set real credentials only in the ignored `.env` file or the deployment secret store. The settings loader reads `.env` without overriding server-provided environment variables. Check delivery with `python manage.py test_smtp_email --recipient your-test-address@example.com`; this sends a real test email.

On Ubuntu/systemd, store the variables in a root-readable environment file outside the repository and add `EnvironmentFile=/etc/potla/lendora.env` to the Django service unit. Restrict that file to the service administrator (for example, mode `600`), then run `sudo systemctl daemon-reload` and restart the service after updating it. Run `python manage.py test_smtp_email` as the service user to verify the deployed configuration.

Run migrations, `python manage.py collectstatic --noinput`, `python manage.py validate_portal`, and `python manage.py check --deploy`. Serve `lendora.wsgi:application` with Gunicorn behind TLS. WhiteNoise serves the local static files. Configure trusted proxy headers and a shared cache for distributed throttling. Never deploy with debug enabled. Use isolated infrastructure for development and production.

## Source layout

- `lending/rest/`: DRF resources, typed input serializers, JWT handling, governance, read models and PDF/Excel reporting.
- `lending/domain.py`, `finance.py`, `payments.py`: shared, transactional LOS and LMS rules.
- `lending/models.py`, `migrations/`: PostgreSQL/SQLite-compatible records and schema migrations.
- `templates/index.html`: native Django HTML shell with CSRF bootstrap.
- `static/workspace/`: readable JavaScript modules and CSS. Edit directly; no bundler required.
- `static/vendor/`: Bootstrap and Lucide browser distributions and licenses.
- `fixtures/`: illustrative data only. User uploads are stored privately and downloaded only after authorization.

## Operational limits

This is a functional lending reference system, not a certified banking core. Risk categories are explainable policy checks, not calibrated default probabilities. KYC and credit evidence are reviewed by staff; no live bureau result is fabricated. Bespoke regulatory workflows, independent immutable storage, retention controls, malware scanning, vault-managed keys, backups and disaster recovery must be configured and tested by the deploying institution. No customer data, database files, secrets, installed dependencies, or authentication tokens are included in the source ZIP.

The architectural illustration was generated for this project. Manrope is distributed under its included open font license; example portraits are from Random User. Replace demonstration assets and records before a live rollout.

### Branches and custom roles

Branch managers can read only borrowers, loan accounts and receipts in their assigned branch. Support executives can handle tickets but do not receive private KYC files, credit assessments, income details, or payment ledgers. System administrators can configure operations and manage non-administrative users; they cannot elevate a user to super administration or make credit decisions. Super administrators can define a limited custom role from an operational template in Administration → Role permissions. A custom role can remove capabilities but can never exceed its template. All protected actions re-check capabilities server-side.

### Optional mobile verification

Set `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_VERIFY_SERVICE_SID` for your institution's Twilio Verify service. A private customer saves an E.164 mobile number and chooses Verify mobile in My profile. Codes are checked by the provider, bound to the saved number and device session, and expire after ten minutes. Editing the number clears verification. Demo workspaces never send real SMS. Configure shared Django caching for multiple production workers. SMS verification is separate from automatic marketing or payment messages.

Loan application submission also requires verifying the application's mobile number and registered email address. Put the credentials in the project-root `.env` file; `.env.example` is only a blank template and is not loaded by Django. `TWILIO_VERIFY_SERVICE_SID` must be the Verify Service SID beginning with `VA`, not an API Key SID beginning with `SK`. Set the Verify Service to six-digit codes. Twilio trial accounts may send SMS only to destination numbers verified in Twilio Console. For email OTP, configure and attach a SendGrid integration to the Verify Service's Email channel, then set the SendGrid values in `.env`; environment variables alone do not enable Twilio email delivery.

`OTP_PROVIDER=auto` uses Twilio when its configuration is complete; with `DEBUG=1`, it otherwise uses a local SMTP-backed development provider. In that development mode, the mobile code is emailed to the registered account address and the interface identifies it as a simulation; it does not verify ownership of a real phone number. Set `OTP_PROVIDER=twilio` to require Twilio, or `OTP_PROVIDER=development` to force the development provider locally. The development provider is disabled when `DEBUG=0` and must never be used for production applications.

## Upgrading an earlier PostgreSQL workspace

Back up the original database and stop incoming writes first. Point this Django deployment at the same PostgreSQL database, run `python manage.py migrate`, then `python manage.py import_legacy_lending --dry-run`. Review the counts and run `python manage.py import_legacy_lending` to import private institutions. The importer preserves borrower IDs, application terms, ledger balances, receipts, uploaded documents, outstanding gateway orders and audit events. It copies records transactionally, refuses identity conflicts, records an import digest, and never modifies the source tables. Re-running is idempotent. Demo workspaces are skipped unless explicitly requested.

Existing password hashes are verified with the old algorithm once, then upgraded to Django's normal password hasher on successful login. Stored recovery hashes remain usable and are rotated at reset. Old sessions and authentication challenges are intentionally not imported: customers must sign in again to obtain JWT credentials. If independent data already exists in the target institution, the importer refuses to merge automatically; reconcile the two installations under a supervised migration plan.

For routine maintenance, run `python manage.py flushexpiredtokens` and `python manage.py clearsessions` on your scheduler.

## Downloading the project

Use `/download-project/` in the running application to save `potla-los-lms.zip`. The project download is source-only and does not require a customer account.
