# Payfast setup — owner actions and integration guide

## 1. Start with the owner, not the developer

The **Other Garments business owner** should create the merchant account at https://registration.payfast.io/ and supply verification documents, bank details, and business information directly to Payfast. The developer must not collect or hold the owner's online banking password, card number, or merchant secret in a chat.

The owner must review the available payment types and transaction fees in their own merchant dashboard. Do not promise SnapScan, Zapper or automated courier payments unless the provider confirms and activates them.

## 2. Local demo first

`OG_PAYMENT_MODE=demo` is the default. Test orders must not be treated as paid orders. Card/EFT selections are only demonstrative. No Payfast account is required for local development.

## 3. Sandbox later

You need a public HTTPS callback URL (Payfast cannot send ITNs to `localhost`). Set environment variables in a private secret store or systemd environment file:

```
OG_PUBLIC_URL=https://YOUR_ACTUAL_DOMAIN
OG_PAYMENT_MODE=sandbox
OG_PAYFAST_MERCHANT_ID=YOUR_SANDBOX_MERCHANT_ID
OG_PAYFAST_MERCHANT_KEY=YOUR_SANDBOX_MERCHANT_KEY
OG_PAYFAST_PASSPHRASE=YOUR_PRIVATE_SANDBOX_PASSPHRASE
```

Do **not** commit these values to GitHub. Sandbox IDs/keys are not the same as live credentials. Configure the Payfast passphrase in the account's security settings. The application creates POST forms for `https://sandbox.payfast.co.za/eng/process` and a callback at `/api/payment/payfast/itn`.

Run a full test checkout and confirm it only becomes `PAID_SANDBOX` after a genuine, independently validated Payfast ITN. Try cancel, failure, duplicate notification, expired checkout and amount mismatch.

## 4. Live activation after testing

- Replace sandbox credentials with the owner's live Merchant ID, Merchant Key and secret passphrase.
- Set `OG_PAYMENT_MODE=live`, `OG_PUBLIC_URL` to the real HTTPS domain and `OG_ENABLE_LIVE_PAYMENTS=YES_I_HAVE_TESTED_SANDBOX`.
- Check current official Payfast callback source IP ranges because providers can change them.
- Verify Payfast's official account status, charge/refund policy and available payment methods.
- Conduct a low-value, fully reconciled live transaction with the business owner's approval, and a refund test where appropriate.
- Verify order totals, verified paid state, inventory, delivery notification, duplicate prevention and rollback.

## 5. Business rules

- Hosted payments: payment card details are entered on Payfast, never stored in this project.
- Guest and registered customers both use the same server-calculated pricing and checkout.
- The client browser returning from Payfast is **not** proof that the order is paid.
- Unpaid checkout stock reservations expire after 30 minutes.
- Late verified payments are flagged `PAYFAST_REVIEW` for manual reconciliation, not automatically shipped.
- Cash on delivery is disabled until actual approved collection/delivery locations are configured.
- Manual EFT has not been implemented as a verified production payment method.

Official integration docs: https://developers.payfast.co.za/docs
Official ITN guidance: https://developers.payfast.co.za/docs/itn-instant-transaction-notification/

## Limitations

The integration has automated unit tests and mocked server-to-server validation. It **has not** yet been exercised against Payfast's actual sandbox servers or a real bank. This is a launch candidate, not a declaration of production readiness.
