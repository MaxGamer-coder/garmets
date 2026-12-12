# Other Garments — release gate

## Owner must confirm
- [ ] Actual retail prices for all 85 active products, incl. VAT treatment.
- [ ] Product names, descriptions, owned/licensed images, sizes, and variant-level stock.
- [ ] The business name and lawful operator details; valid contact phone/email and collection address.
- [ ] Shipping fees, free-delivery policy, dispatch times, stock-outs and returns procedure.
- [ ] Policies: privacy, returns, delivery and consumer terms, including customer rights under applicable South African laws.
- [ ] Business-owned domain, hosting payment and ongoing operational responsibility.
- [ ] Business-owned Payfast account and payout bank account.

## Developer must finish and verify on actual hosting
- [ ] Make verified HTTPS website available behind a production reverse proxy.
- [ ] Keep the admin server private on 127.0.0.1:8002 with SSH tunnelling and 2FA; do not publish port 8002.
- [ ] Migrate only owner-approved product information and actual stock (avoid existing demo customer data).
- [ ] Configure outbound transactional email for account recovery, verification and order updates.
- [ ] Enable Payfast sandbox, test real callback notifications, cancellation, duplicate callbacks, signature and amount checks, and delayed/failed payments.
- [ ] Complete a live payment test **only after** merchant approval and owner consent.
- [ ] Review backup retention and perform a clean restore into a separate server.
- [ ] Arrange a qualified security review of the Python service and deployment before handling public customer data.
- [ ] Perform complete desktop and mobile browser checks (not only API checks).
- [ ] Verify monitoring, alerting, fraud/chargeback handling, refunds and support contact.
- [ ] Get written client approval for public launch and GitHub/portfolio use, including image rights.

## Current status

Local demo tests: **performed**.
Hosted Payfast callback test: **not performed**.
Production security review: **not performed**.
Public website deployment: **not performed**.
Live payments: **disabled**.
Email delivery: **not configured**.
