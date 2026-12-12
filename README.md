# Other Garments — Fashion e-commerce application

A full-stack clothing-store project developed for Other Garments. Includes a mobile-first storefront, product catalogue, customer accounts, guest checkout, inventory and order management, private admin dashboard, and a Payfast **hosted-checkout integration scaffold**.

**Important:** `OG_PAYMENT_MODE=demo` by default. A real launch needs the business owner's approval, merchant onboarding, a publicly reachable HTTPS domain, confirmed prices/stock, transactional email setup, and production security testing. This source repository does **not** represent a live, PCI-certified or legally approved store.

## Quick start (local demo)

Install Python 3.11+ and run:

```bash
python server.py --port 8001
```

Create your own admin password at first startup and visit http://localhost:8001. On Windows, you can double-click `START_STOREFRONT.bat`.

In a second terminal, start the private admin server:

```bash
python server.py --admin --port 8002
```

The first admin launch guides you through authenticator-app 2FA. Admin access is limited to `127.0.0.1:8002`. For a remote server, access it using an SSH tunnel rather than exposing admin port 8002 to the public internet.

## Payments

- `demo`: local test orders only; no real money is moved.
- `sandbox`: builds signed Payfast-hosted payment forms and verifies Payfast ITN notifications. Requires real sandbox credentials and a public HTTPS callback URL.
- `live`: **locked by default**. Requires merchant credentials, confirmed HTTPS callback, official merchant approval, tested sandbox flows, and an explicit environment opt-in.

Payfast **never** proves payment by redirecting the browser back to the store. Only a valid server-to-server notification with matching order, amount, merchant, signature and independent Payfast confirmation marks a payment as paid. Checkout reservations expire after 30 minutes; a payment confirmed later is flagged for manual reconciliation.

Read `PAYMENTS_SETUP.md` and `LAUNCH_CHECKLIST.md` for detailed steps.

## Important data boundaries

- SQLite files, auth configuration, backups, credentials and `*.env` files are gitignored.
- The client-supplied `images/` folder is **not** included in the public source-code release by default. Permission is required before publishing those images.
- A source-only clone needs product photos copied into `images/` from the private client handover to display them.
- Catalogue prices are developer suggestions, **not approved retail prices**.
- Legal policy pages are drafts and need business-owner approval and any necessary South African legal review.
- Use a strong private admin password and never store production customer data in a public repository.

## Tests

```bash
python test_release.py
node --check app-v1161.js
python -m compileall -q .
```

The test suite uses isolated temporary databases; it does not edit your real store. The local API and signatures have been tested, but real Payfast, live SMTP, and a public deployment have **not** been tested.

## Project ownership

Client branding, photographs and catalogue material remain subject to the owner's rights and any written project agreement. Do not assume third-party images, logos or customer data may be published in a public repository. No public software license is supplied here pending the rights agreement.
