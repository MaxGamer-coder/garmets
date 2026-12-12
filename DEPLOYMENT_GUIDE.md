# Deployment outline (for a server administrator)

**Not a one-click deployment.** Use a properly maintained Linux VPS or equivalent service with persistent storage, TLS and a reverse proxy. The Python standard-library HTTP server needs a production security and operations review; it is not independently certified production infrastructure.

## Deployment architecture

```
Visitors -> HTTPS (Caddy/NGINX) -> 127.0.0.1:8001 (storefront)
                                    | 
                              private SQLite data
                                    |
Owner -> SSH tunnel only ---------> 127.0.0.1:8002 (admin, TOTP 2FA)
```

Neither the SQLite database nor `/admin.html` may be served publicly. Restrict inbound firewall access to SSH, HTTP and HTTPS; do not expose ports 8001 or 8002.

## Caddy example

```
YOUR-REAL-DOMAIN.example {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8001
}
```

Replace the domain with the actual registered site domain and configure DNS before starting. Caddy can handle certificates when DNS and port forwarding are correctly configured. Set `OG_PUBLIC_URL=https://YOUR-REAL-DOMAIN.example` on the storefront service.

## Initial admin setup

Start storefront once with a secure `OG_ADMIN_PASSWORD` (minimum 12 characters) held in private service environment settings; ensure `store.sqlite3` is on a persistent, access-restricted filesystem. Run the admin service interactively first to enrol the owner into TOTP. After that, run it under a service manager bound to localhost. Do not expose TOTP setup keys.

To access the private admin interface remotely:

```
ssh -L 8002:127.0.0.1:8002 USER@SERVER_HOST
```

Then browse `http://127.0.0.1:8002` on the owner's trusted machine, keeping the SSH tunnel running.

## Operations

- Run as a dedicated unprivileged service account, not root.
- Keep the data directory private; `store.sqlite3` and `auth.local.json` must never be placed in a public web root or Git repository.
- Run `python backup.py` regularly; independently back up images too.
- Test a full restore on an isolated server.
- Monitor uptime, request errors, transaction verification failures and disk usage.
- Apply OS/security updates and restrict operator access.
- Run the actual Payfast sandbox before live merchant activation.

This document deliberately does not mark the store production-ready. Live hosting and security deployment depend on the owner's account, domain and an operator performing a separate real-world assessment.
