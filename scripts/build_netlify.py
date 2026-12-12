"""Netlify build: copy public assets and configure the Render API proxy."""
from pathlib import Path
from urllib.parse import urlparse
import os,shutil,re
root=Path(__file__).resolve().parents[1]
pub=root/'dist'
if pub.exists():shutil.rmtree(pub)
pub.mkdir()
files=('index.html','product.html','policies.html','style.css','style-v115.css','app-v1161.js','customer-v115.js','visual.js','robots.txt','catalogue-preview.json')
for name in files:shutil.copy2(root/name,pub/name)
shutil.copytree(root/'images',pub/'images')
url=os.environ.get('RENDER_API_URL','').strip().rstrip('/')
if url:
 parsed=urlparse(url)
 if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ('','/') or parsed.query or parsed.fragment:raise SystemExit('RENDER_API_URL must be an HTTPS origin, e.g. https://other-garments-api.onrender.com')
 routes=(f'/api/* {url}/api/:splat 200',f'/auth/* {url}/auth/:splat 200')
 (pub/'_redirects').write_text('\n'.join(routes)+'\n')
 print('Netlify storefront configured to proxy API to:',url)
else:
 print('WARNING: RENDER_API_URL not configured. This deployment displays the design, but login, catalogue and checkout will not work until it is set and the site rebuilt.')
 (pub/'_redirects').write_text('# Add RENDER_API_URL in Netlify environment variables and redeploy\n')
(pub/'_headers').write_text("""/images/*
  Cache-Control: public, max-age=31536000, immutable
/*.js
  X-Content-Type-Options: nosniff
/*.css
  X-Content-Type-Options: nosniff
/*
  Referrer-Policy: strict-origin-when-cross-origin
  X-Frame-Options: DENY
  Permissions-Policy: camera=(), microphone=(), geolocation=()
""")
