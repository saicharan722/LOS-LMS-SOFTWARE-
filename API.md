# Lendora REST API v1

Base: `/api/v1/`. JSON responses. Protected resources require `Authorization: Bearer <JWT>`. The API returns 401 for a missing/expired/revoked credential and 403 for a denied operation. Errors contain `error` and, for serializer validation, optional `fields`. Multipart uploads accept PDF/JPEG/PNG under 3 MB. List endpoints support `page`, `page_size` (1–100), `search`, `status` and a restricted `ordering` parameter. All read models are workspace and role scoped.

## Authentication

First GET `/` to obtain the Django `csrftoken` cookie. Include that cookie and its `X-CSRFToken` header on auth POSTs. The refresh cookie is intentionally never returned in JSON. Use same-origin credentials. For production native clients, preserve the cookie jar and CSRF header rather than embedding credentials in source code.

| Method / path          | Input or result                                                                          |
| ---------------------- | ---------------------------------------------------------------------------------------- |
| POST `auth/demo/`      | Create an isolated demonstration institution and return its access token (if enabled)    |
| POST `auth/register/`  | `name,email,password`; creates a customer only, returns recovery key once                |
| POST `auth/login/`     | `email,password`; returns access + scoped workspace, or OTP challenge if MFA is required |
| POST `auth/otp/`       | `email`; optional passwordless email challenge when permitted                            |
| POST `auth/verify/`    | `challenge,code`; verifies a single-use, time-limited code                               |
| POST `auth/refresh/`   | HttpOnly refresh cookie + CSRF; rotates refresh and returns a new access JWT             |
| POST `auth/logout/`    | Bearer access; revoke device and clear refresh cookie                                    |
| POST `auth/reset/`     | `email,password,recovery`; rotate password and recovery key                              |
| GET `workspace/`       | Unified, actor-scoped dashboard snapshot                                                 |
| POST `workspace/role/` | `role`; demo only; revoke previous role's tokens and issue fresh tokens                  |
| GET / PATCH `me/`      | View or update allowed personal and financial fields                                     |

## Loan origination

| Resource                                         | Operations                                                                                                                          |
| ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------- |
| `products/`, `products/{id}/`                    | GET catalog; POST create; PATCH non-pricing settings. Existing pricing changes must use governance                                  |
| `applications/`                                  | GET list; non-customer/demo application POST with product, amount, tenure and applicant details                                      |
| `applications/submit/`                           | Customer POST with the application fields plus `submission_id`; validates and sends OTP, but does not yet create a LOS application |
| `applications/verification/pending/`             | Customer GET to resume their own pending email verification                                                                         |
| `applications/verification/{id}/`               | Customer GET verification state; access is scoped to the signed-in customer                                                        |
| `applications/verification/{id}/verify/`         | Customer POST `{code}`; successful verification creates the submitted LOS application                                              |
| `applications/verification/{id}/resend/`         | Customer POST an empty body to resend after the 45-second cooldown                                                                 |
| `applications/{id}/`                             | GET case file, terms, history and eligibility results                                                                               |
| `applications/{id}/advance/`                     | POST officer check, verified score, recommended principal, remarks                                                                  |
| `applications/{id}/assign/`                      | POST assigned officer and priority                                                                                                  |
| `applications/{id}/notes/`                       | POST internal note; not exposed to customers                                                                                        |
| `applications/{id}/request-document/`            | POST document category and customer-facing message                                                                                  |
| `applications/{id}/decision/`                    | POST Approved/Rejected/Returned, rationale, approved principal/rate/term. Approval requires officer forwarding                      |
| `applications/{id}/sanction/`                    | POST approved-case terms; issue time-limited letter                                                                                 |
| `applications/{id}/accept/`                      | POST customer acceptance of their own unexpired sanction                                                                            |
| `applications/{id}/resubmit/`                    | POST returned application for reconsideration                                                                                       |
| `documents/`                                     | GET metadata; POST multipart `file,app,category` and optional `replace`                                                             |
| `documents/{id}/file/`, `documents/{id}/review/` | Authorized attachment GET; reviewer outcome and remarks POST                                                                        |

## Loan management

POST `applications/{id}/disburse/` records the already-completed bank transfer. Require accepted terms, reference, settled date and confirmation for live loans. GET `payments/` lists receipts. POST `payments/` with `id,due` simulates one full instalment **only in a demo**. `checkout/` proxies configured hosted payment orders and verifies captures server-side. Raw signed webhooks use `/api/payments/webhook`.

Finance POST endpoints: `finance/receive/`, `finance/remind/`, `finance/follow-up/`, `finance/complete/`, `finance/reminders/`, `finance/import/`, `finance/review/`. These operations require finance or administrator authorization. Confirming a bank credit is separate from reconciliation.

## Administration and reporting

- `users/` GET/POST; `users/{id}/` PATCH. Staff account provisioning is restricted; public registration cannot pick roles.
- `branches/` GET/POST; `governance/` GET/POST proposals; `governance/{id}/` POST independent approval or rejection.
- `audit/` GET lending events with sign-in and session events; administrator only.
- `notifications/` GET; POST mark visible notifications read.
- `tickets/` GET/POST; `tickets/{id}/replies/` POST a message and optional resolution.
- `reports/{kind}/?format_file=pdf|xlsx&from=YYYY-MM-DD&to=YYYY-MM-DD&branch=...`. Kinds: `applications,portfolio,risk,documents,collections,audit`. For `statement,schedule,sanction` include the authorized loan `id`; for `receipt` use the authorized transaction `id`.

The same database transaction updates the application/loan, event history and audit record. Concurrency uses PostgreSQL `SELECT FOR UPDATE`. SQLite is intended for local single-user evaluation only.

- `roles/` GET permission templates/custom roles; POST `{name, base, permissions}`. Only super administrators can create a custom role; permissions must be a subset of the base.
- `me/mobile/start/`, `me/mobile/verify/` POST optional SMS proof for a signed-in private account. Check payload: `{code}`. Requires configured Twilio Verify. Demo use is forbidden.

Customer application OTPs are sent only to the customer’s registered email address. Codes are six digits, expire after five minutes, and allow five incorrect attempts per code. The same application reference appears in the OTP and post-verification confirmation emails. The pending application payload is encrypted at rest and removed after successful submission; only a keyed OTP digest is stored. Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TLS`, `SMTP_SSL`, and `SMTP_TIMEOUT` for real SMTP delivery. Use `python manage.py test_smtp_email --recipient address@example.com` to send a real test message. No OTP is returned in API responses. The legacy customer POST to `applications/` is rejected outside demo mode so it cannot bypass this flow.
