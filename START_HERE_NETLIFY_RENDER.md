# Other Garments — Netlify + Render deployment guide

## Deployment architecture

- **Netlify:** public storefront, product photographs, CSS and JavaScript (fast CDN delivery).
- **Render:** Python API for product data, customer accounts, simulated checkout, and order tracking.
- **Separate admin:** still restricted to local-only access. This package deliberately does NOT expose admin functions on the public Render API. A proper remotely accessible, owner-only administration solution is **not finished**, and needs implementation before operational handover.
- **Payment mode:** `demo`. **No money is collected.** Google/Apple social authentication is not configured.

The package contains all 85 visible product listings and 191 existing clothing image assets. Prices are suggested developer prices pending the owner's approval.

## Fastest: show the customer a storefront preview (no backend)

1. Extract **Other_Garments_Netlify_Preview.zip** (the second ZIP supplied with this build).
2. Drag the contents of the extracted folder to Netlify's manual site deployment.
3. The product images, navigation and product catalogue will load, even without Render. The website displays a clear catalogue-preview notice and does NOT accept checkout or login until you configure the backend.
4. Do not claim this is an operational store or collect real customer orders this way.

## Full Netlify + Render integration

### 1. Prepare a **private** GitHub repository

Upload this entire project folder to a private GitHub repository. It contains client-supplied photographs. Obtain the owner's permission before publishing product assets in a public repository. `.gitignore` excludes credentials and databases; check the actual `git status` before pushing.

### 2. Deploy the Python API on Render

Connect that repository to Render. Use **Blueprints** (`render.yaml`) or create a Python web service using:

- Build: `pip install -r requirements-auth.txt`
- Start: `python server.py --host 0.0.0.0 --port $PORT`
- Health-check path: `/healthz`
- Environment: `OG_PAYMENT_MODE=demo`, `OG_ADMIN_PASSWORD` = a strong secret (Render Blueprint can auto-generate one).

Save Render's service URL, e.g. `https://other-garments-api.onrender.com`. Test `https://YOUR-RENDER-SERVICE.onrender.com/healthz` — you should receive a JSON response with `ok: true`.

The **free Render plan is preview-only** because its local filesystem is ephemeral; database changes, accounts and orders may disappear when the service restarts or redeploys. Do not use free Render + SQLite to accept actual customer information or commercial orders.

### 3. Connect Netlify to the same private repository

- Deploy from GitHub with repository base at the root.
- Build command: `python3 scripts/build_netlify.py`
- Publish directory: `dist`
- Netlify environment variable: `RENDER_API_URL=https://YOUR-RENDER-SERVICE.onrender.com` (use the exact HTTPS Render origin, no trailing path).
- Trigger a fresh Netlify deploy after adding the environment variable.

The build script creates Netlify's `_redirects` routes. Requests for `/api/*` and `/auth/*` are securely proxied to Render, so existing frontend API paths continue working. Product images are served directly from Netlify's CDN; newly uploaded image IDs can fall back to the Render media endpoint.

### 4. Complete the origin configuration on Render

After Netlify gives you the actual site URL, open the Render service's **Environment** settings and set:

`OG_PUBLIC_URL=https://YOUR-SITE.netlify.app`

Use the exact Netlify URL, with no slash at the end. Redeploy/restart Render. This controls allowed API request origins, secure session cookies and social-login return URLs. If you later add a custom domain, update this value and redeploy accordingly. Only one canonical storefront origin is permitted by default.

### 5. Test on PC and mobile

Check the catalogue and all photography; add to bag; change quantities; try guest checkout using **test details only**; register a **test account**; sign in and out; view the test order; refresh. Both Netlify and Render must be connected for ordering and account functions to work. Google/Apple buttons are intentionally unconfigured and may show 'unavailable'.

**Caution:** External Netlify-to-Render cookie forwarding has not been tested on a deployed URL here. Confirm real browser session persistence on the deployed origin before promising a working customer login.

## Production data storage — required before real customers

The current backend uses SQLite. Render free storage does **not** persist. On a suitable paid Render service, configure a persistent disk mounted at `/var/data` and set `OG_DATA_DIR=/var/data`. This stores `store.sqlite3`, uploaded images and backups on the disk. Copy real data into the persistent location only with a verified backup/restore plan.

A production release also requires a supported application-serving and security setup, user-session and integration testing, backups and recovery, a real remotely accessible secure admin solution, and the owner's acceptance of the price/stock/policies.

## Payments — not enabled

The current storefront shows demo checkout; there is no automatic money transfer. To activate hosted Payfast checkout later, the owner needs a verified merchant account and domain, merchant IDs/key/passphrase, accurate approved totals, callback testing, and sandbox success/failure tests. The server can accept a separate direct ITN URL through `OG_PAYFAST_NOTIFY_URL=https://YOUR-RENDER-SERVICE.onrender.com/api/payment/payfast/itn`; the customer return URL stays on Netlify. NEVER enable live mode based solely on a successful browser redirect. Independently verify notification signatures, amounts and callback source.

Email/password sign-in exists, but password recovery emails require transactional SMTP. Google and Apple buttons remain unconfigured. No automated courier or Instagram integration has been added.

## Test commands

```bash
python test_release.py
node --check app-v1161.js
python scripts/build_netlify.py
```

For local backend testing, set a private `OG_ADMIN_PASSWORD` and run `python server.py --port 8001`. For the separate local admin portal, run `python server.py --admin --port 8002` and complete authenticator setup. Never expose port 8002 to the public internet.

## Checks still required

- Real deployment of both services and Netlify proxy/cookie tests.
- Responsive testing in real Chrome/Safari and current Android/iOS browsers.
- Persistent database and private remote administration before real clients/orders.
- Correct prices, product photos, stock and business policies approved by the owner.
- Merchant credentials and complete sandbox payment tests before live payments.
- Production security review, backups and operational monitoring.

This is a **public-preview and deployment preparation package**, not a security-certified production e-commerce platform.
