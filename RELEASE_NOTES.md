# Other Garments — Launch Candidate (December 2026)

Built from the repaired V11.6.1 storefront, preserving 85 active priced products and 191 original photographs.

## Changes
- Payfast-hosted payment form generation (demo / sandbox / explicit live modes).
- Server-side Payfast ITN handling: ordered signed fields, merchant/order/amount verification and independent provider confirmation.
- Provider callback never trusts an unverified browser redirect.
- Public HTTPS host support through a trusted reverse proxy.
- Payment status controls preventing fulfilment before verified gateway payment.
- Unpaid checkout reservation expiry and late-payment manual review.
- Payment retry endpoint restricted by private order tracking token.
- GitHub-safe documentation, launch checklist, Payfast setup and deployment outline.
- Separate owner handover and developer source packages.

## Remaining blockers
See LAUNCH_CHECKLIST.md. The site is **not live** and nobody can pay until the owner obtains merchant credentials and a real deployment is tested.
