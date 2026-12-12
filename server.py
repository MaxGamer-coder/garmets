import re, base64, os, shutil, json, sqlite3, secrets, getpass, hmac, hashlib, time, threading, collections, math, struct, contextlib, logging
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlsplit, parse_qs, parse_qsl
from decimal import Decimal
import payfast
import auth_config as auth
from pricing import suggested_price, valid_price
from mail_tools import enqueue
if not __debug__: raise SystemExit('Run without -O: request validation uses assertions.')
import argparse
parser=argparse.ArgumentParser(description="Other Garments launch candidate (local or reverse-proxied)")
parser.add_argument("--port",type=int)
parser.add_argument("--host",default=os.getenv("OG_BIND_HOST","127.0.0.1"),help="Bind address (Render uses 0.0.0.0)")
parser.add_argument("--admin",action="store_true",help="Run private administration server only")
parser.add_argument("--reset-admin-2fa",action="store_true",help="Re-enrol authenticator locally; requires admin password")
parser.add_argument("--store-port",type=int,default=8001,help="Storefront port for links sent by the admin server")
args=parser.parse_args() if __name__=="__main__" else parser.parse_args([])
ADMIN_MODE=args.admin
PORT=args.port or int(os.getenv("PORT",0)) or (8002 if ADMIN_MODE else 8001)
STORE_PORT=args.store_port if ADMIN_MODE else PORT
PUBLIC_URL=auth.public_url(STORE_PORT)
payfast.check_startup(PUBLIC_URL) if not ADMIN_MODE else None
HTTPS=PUBLIC_URL.startswith("https://")
LOCAL_HOST=("127.0.0.1" if ADMIN_MODE else "localhost")+f":{PORT}"
LOCAL_ORIGIN="http://"+LOCAL_HOST
# On a public deployment Caddy passes the exact canonical Host. Local host stays usable.
ALLOWED_STORE_HOSTS={LOCAL_HOST,urlsplit(PUBLIC_URL).netloc}
if os.getenv("RENDER_EXTERNAL_HOSTNAME"):
 ALLOWED_STORE_HOSTS.add(os.environ["RENDER_EXTERNAL_HOSTNAME"].lower())
ALLOWED_STORE_HOSTS.update(h.strip().lower() for h in os.getenv("OG_ALLOWED_HOSTS", "").split(",") if h.strip())
if args.reset_admin_2fa and not ADMIN_MODE:parser.error("--reset-admin-2fa requires --admin")
ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
DATA_ROOT=Path(os.getenv('OG_DATA_DIR',str(ROOT))).resolve()
DATA_ROOT.mkdir(parents=True,exist_ok=True)
DB=DATA_ROOT/'store.sqlite3'
UPLOADS=DATA_ROOT/'images'
UPLOADS.mkdir(parents=True,exist_ok=True)
@contextlib.contextmanager
def db():
 c=sqlite3.connect(DB,timeout=10); c.row_factory=sqlite3.Row
 c.execute('PRAGMA busy_timeout=10000')
 try:
  with c: yield c
 finally: c.close()
existing_db=DB.exists()
with db() as c:
 c.executescript('CREATE TABLE IF NOT EXISTS products(id TEXT PRIMARY KEY, data TEXT NOT NULL); CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,data TEXT NOT NULL); CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY,value TEXT);')
 if not c.execute('SELECT 1 FROM products LIMIT 1').fetchone():
  c.executemany('INSERT INTO products VALUES (?,?)',[(p['id'],json.dumps(p)) for p in json.loads(Path('catalogue.json').read_text())])
 c.commit()
 # Apply V9 retail prices once, including stores upgraded over old databases.
 # Preserve product IDs, stock, archived status, orders, customer records and settings.
 if not c.execute("SELECT 1 FROM config WHERE key='v9_pricing_applied'").fetchone():
  if existing_db:
   folder=DATA_ROOT/'backups'; folder.mkdir(exist_ok=True)
   with sqlite3.connect(folder/f'pre-v9-{time.time_ns()}.sqlite3') as backup:
    c.backup(backup)
  c.execute('BEGIN IMMEDIATE')
  for row in c.execute('SELECT id,data FROM products').fetchall():
   product=json.loads(row['data']); product['price']=suggested_price(product); product['original']=None
   c.execute('UPDATE products SET data=? WHERE id=?',(json.dumps(product),row['id']))
  c.execute('INSERT INTO config VALUES (?,?)',('v9_pricing_applied','true'))
  c.commit()
 if not c.execute("SELECT 1 FROM config WHERE key='password'").fetchone():
  password=os.environ.get('OG_ADMIN_PASSWORD') or getpass.getpass('Create admin password (12+ characters): ')
  if not 12<=len(password)<=128: raise SystemExit('Password must have 12–128 characters')
  salt=secrets.token_hex(16); digest=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),300000).hex(); c.execute('INSERT INTO config VALUES (?,?)',('password',salt+':'+digest))
def setting(c,k,default):
 r=c.execute('SELECT value FROM config WHERE key=?',(k,)).fetchone(); return json.loads(r[0]) if r else default
with db() as c:
 c.executescript("CREATE TABLE IF NOT EXISTS customers(email TEXT PRIMARY KEY, password TEXT NOT NULL, profile TEXT NOT NULL); CREATE TABLE IF NOT EXISTS reviews(email TEXT, product TEXT, rating INTEGER, body TEXT, PRIMARY KEY(email,product));")
with db() as c:
 c.executescript("CREATE TABLE IF NOT EXISTS account_tokens(hash TEXT PRIMARY KEY,email TEXT NOT NULL,purpose TEXT NOT NULL,expires REAL NOT NULL); CREATE TABLE IF NOT EXISTS mail_queue(id INTEGER PRIMARY KEY,address TEXT,subject TEXT,body TEXT,sent INTEGER DEFAULT 0);")
 if 'verified' not in [r[1] for r in c.execute('PRAGMA table_info(customers)')]: c.execute('ALTER TABLE customers ADD COLUMN verified INTEGER DEFAULT 0')
 if 'approved' not in [r[1] for r in c.execute('PRAGMA table_info(reviews)')]: c.execute('ALTER TABLE reviews ADD COLUMN approved INTEGER DEFAULT 0')
with db() as c:
 c.execute('CREATE TABLE IF NOT EXISTS checkout_requests(key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, response TEXT NOT NULL, created REAL NOT NULL)')
 c.execute('CREATE TABLE IF NOT EXISTS admin_audit(id INTEGER PRIMARY KEY, action TEXT NOT NULL, created REAL NOT NULL)')
 c.execute('DELETE FROM account_tokens WHERE expires<=?',(time.time(),))
 c.execute('CREATE TABLE IF NOT EXISTS restock_alerts(email TEXT NOT NULL, product TEXT NOT NULL, PRIMARY KEY(email,product))')
 # Archive the incorrectly labelled image once, including upgraded databases.
 if not c.execute("SELECT 1 FROM config WHERE key='v114_removed_image'").fetchone():
  row=c.execute("SELECT data FROM products WHERE id='83'").fetchone()
  if row:
   old=json.loads(row[0]); old.update(archived=True,sold=True)
   c.execute("UPDATE products SET data=? WHERE id='83'",(json.dumps(old),))
  c.execute("INSERT INTO config VALUES ('v114_removed_image','true')")

with db() as c:
 c.execute('CREATE TABLE IF NOT EXISTS social_identities(provider TEXT NOT NULL, subject TEXT NOT NULL, email TEXT NOT NULL, PRIMARY KEY(provider,subject), FOREIGN KEY(email) REFERENCES customers(email))')
 c.execute('CREATE TABLE IF NOT EXISTS customer_sessions(hash TEXT PRIMARY KEY,email TEXT NOT NULL,expires REAL NOT NULL)')
 c.execute('DELETE FROM customer_sessions WHERE expires<=?',(time.time(),))

def session_cookie(c,email,remember=False):
 token=secrets.token_urlsafe(32); lifetime=2592000 if remember else 28800
 c.execute('DELETE FROM customer_sessions WHERE expires<=?',(time.time(),))
 c.execute('INSERT INTO customer_sessions VALUES (?,?,?)',(token_digest(token),email,time.time()+lifetime))
 return 'ogc='+token+'; HttpOnly; SameSite=Lax; Path=/'+('; Secure' if HTTPS else '')+(f'; Max-Age={lifetime}' if remember else '')

def social_account(c,provider,claims):
 subject=claims.get('sub'); assert isinstance(subject,str) and 0<len(subject)<=255
 row=c.execute('SELECT email FROM social_identities WHERE provider=? AND subject=?',(provider,subject)).fetchone()
 if row:return row[0]
 email=str(claims.get('email','')).strip().lower()
 if not valid_email(email) or claims.get('email_verified') not in (True,'true'):raise ValueError('Verified email required')
 if c.execute('SELECT 1 FROM customers WHERE email=?',(email,)).fetchone():raise ValueError('Existing account: sign in using the original method')
 name=str(claims.get('name',''))[:120]
 c.execute('INSERT INTO customers(email,password,profile,verified) VALUES (?,?,?,1)',(email,password_hash(secrets.token_urlsafe(48)),json.dumps({'name':name,'address':'','wish':[]})))
 c.execute('INSERT INTO social_identities VALUES (?,?,?)',(provider,subject,email))
 return email

sessions={}
session_lock=threading.Lock()
ADMIN_COOKIE='og_admin_v116'
ADMIN_IDLE=900
ADMIN_MAX=28800
ADMIN_GET={'/api/admin/catalogue','/api/admin/settings','/api/admin/reviews','/api/admin/analytics','/api/admin/orders','/api/admin/audit'}
ADMIN_POST={'/api/login','/api/logout','/api/admin/product','/api/admin/order','/api/admin/settings','/api/admin/review'}
STORE_STATIC={'/','/index.html','/product.html','/style.css','/customer-v115.js','/app-v1161.js','/style-v115.css','/visual.js','/policies.html'}
STORE_GET={'/healthz','/api/payment/config','/','/index.html','/product.html','/style.css','/customer-v115.js','/app-v1161.js','/style-v115.css','/visual.js','/policies.html','/api/products','/api/settings','/api/reviews','/api/customer','/api/auth/config','/auth/google/start','/auth/apple/start','/auth/google/callback'}
STORE_POST={'/api/payment/start','/api/customer/register','/api/customer/login','/api/customer/logout','/api/customer/forgot','/api/customer/resend','/api/customer/reset','/api/customer/verify','/api/customer/profile','/api/customer/password','/api/restock','/api/customer/review','/api/track','/api/orders','/api/quote','/auth/apple/callback'}
ADMIN_STATIC={'/','/admin.html','/admin-v116.js','/admin-v116.css'}
def totp(secret,step):
 key=base64.b32decode(secret+'='*((-len(secret))%8))
 digest=hmac.new(key,struct.pack('>Q',step),hashlib.sha1).digest()
 offset=digest[-1]&15
 return str((struct.unpack('>I',digest[offset:offset+4])[0]&0x7fffffff)%1000000).zfill(6)
def matching_step(secret,code,now=None):
 if not isinstance(code,str) or not re.fullmatch(r'[0-9]{6}',code):return None
 step=int((time.time() if now is None else now)//30)
 for n in (step,step-1,step+1):
  if hmac.compare_digest(totp(secret,n),code):return n
 return None
def admin_password_ok(c,password):
 if not isinstance(password,str) or not 12<=len(password)<=128:return False
 stored=c.execute("SELECT value FROM config WHERE key='password'").fetchone()[0]
 return hmac.compare_digest(stored,password_hash(password,stored.split(':')[0]))
def enroll_admin():
 with db() as c: current=setting(c,'admin_totp_secret',None)
 if current and not args.reset_admin_2fa:return
 with db() as c:
  if not admin_password_ok(c,getpass.getpass('Confirm existing admin password: ')):raise SystemExit('Incorrect admin password. No configuration changed.')
 secret=base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=')
 print('Add a time-based account named Other Garments Admin in your authenticator app.\nSetup key (keep private): '+secret,flush=True)
 for _ in range(5):
  code=getpass.getpass('Enter current six-digit authenticator code: ').strip()
  step=matching_step(secret,code)
  if step is not None:
   with db() as c:
    c.execute('BEGIN IMMEDIATE')
    for key,value in [('admin_totp_secret',secret),('admin_totp_last',step)]:c.execute('INSERT OR REPLACE INTO config VALUES (?,?)',(key,json.dumps(value)))
    c.execute('INSERT INTO admin_audit(action,created) VALUES (?,?)',('admin 2FA enrolled/reset',time.time()))
   print('2FA configured. Wait for a NEW code before signing in.',flush=True);return
 raise SystemExit('2FA not configured: too many invalid codes.')
rate_lock=threading.Lock()
rate_windows={}
def permitted(ip,path):
 rules={'/api/login':(5,300),'/api/customer/login':(12,60),'/api/customer/register':(8,60),'/api/customer/forgot':(8,60),'/api/customer/resend':(8,60),'/api/customer/reset':(12,60),'/api/customer/verify':(12,60),'/api/track':(30,60),'/api/orders':(40,60),'/api/quote':(90,60),'/api/restock':(8,60),'/api/customer/password':(6,60)}
 limit,window=rules.get(path,(120,60)); now=time.monotonic()
 with rate_lock:
  for k,v in list(rate_windows.items()):
   if not v or now-v[-1]>rules.get(k[1],(120,60))[1]: rate_windows.pop(k,None)
  q=rate_windows.setdefault((ip,path),collections.deque())
  while q and now-q[0]>=window:q.popleft()
  if len(q)>=limit:return False
  q.append(now);return True

def expire_unpaid(c):
 """Release abandoned checkout reservations, but retain orders for reconciliation.

 A late provider confirmation goes to PAYFAST_REVIEW, NEVER auto-fulfilment.
 """
 now=time.time()
 for row in c.execute('SELECT id,data FROM orders').fetchall():
  order=json.loads(row['data'])
  if order.get('status')=='Pending' and order.get('payment') in ('PAYFAST_PENDING','PAYFAST_SANDBOX_PENDING') and order.get('payment_expires',now+1)<now:
   order.update(status='Cancelled',payment='PAYFAST_EXPIRED',payment_note='Checkout expired before a confirmed payment. Check provider account for any late payment.')
   c.execute('UPDATE orders SET data=? WHERE id=?',(json.dumps(order),row['id']))

def reserved(c):
 expire_unpaid(c)
 totals=collections.Counter(); variants=collections.Counter()
 for r in c.execute('SELECT data FROM orders'):
  o=json.loads(r[0])
  if o.get('deducted') or o.get('status')!='Pending':continue
  for i in o['items']:
   totals[i['id']]+=i['qty']; variants[i['id'],i['size'],i.get('color')]+=i['qty']
 return totals,variants

def check_webp(raw):
 # Check RIFF container and dimensions. Browser upload path re-encodes photos.
 if not 20<=len(raw)<5000000 or raw[:4]!=b'RIFF' or raw[8:12]!=b'WEBP' or int.from_bytes(raw[4:8],'little')+8!=len(raw):return False
 pos=12; dimensions=None; image=False
 while pos+8<=len(raw):
  tag=raw[pos:pos+4]; n=int.from_bytes(raw[pos+4:pos+8],'little'); start=pos+8; end=start+n
  if end>len(raw):return False
  if tag==b'VP8X' and n>=10:
   if raw[start]&2:return False
   dimensions=(1+int.from_bytes(raw[start+4:start+7],'little'),1+int.from_bytes(raw[start+7:start+10],'little'))
  elif tag==b'VP8 ' and n>=10 and raw[start+3:start+6]==b'\x9d\x01\x2a':
   image=True; dimensions=dimensions or (int.from_bytes(raw[start+6:start+8],'little')&16383,int.from_bytes(raw[start+8:start+10],'little')&16383)
  elif tag==b'VP8L' and n>=5 and raw[start]==47:
   image=True; bits=int.from_bytes(raw[start+1:start+5],'little'); dimensions=dimensions or (1+(bits&16383),1+((bits>>14)&16383))
  pos=end+(n%2)
 return bool(image and dimensions and pos==len(raw) and all(1<=d<=2400 for d in dimensions))

def token_digest(token): return hashlib.sha256(token.encode()).hexdigest()
def valid_email(email): return len(email)<=254 and bool(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email))
def issue_token(c,email,purpose):
 # Limit each account to one fresh message per minute; invalidate prior links on reissue.
 now=time.time(); lifetime=3600 if purpose=='reset' else 86400
 if c.execute('SELECT 1 FROM account_tokens WHERE email=? AND purpose=? AND expires>?',(email,purpose,now+lifetime-60)).fetchone(): return
 token=secrets.token_urlsafe(32); c.execute('DELETE FROM account_tokens WHERE email=? AND purpose=?',(email,purpose)); c.execute('INSERT INTO account_tokens VALUES (?,?,?,?)',(token_digest(token),email,purpose,now+lifetime))
 base=os.environ.get('OG_PUBLIC_URL',f'http://localhost:{PORT}').rstrip('/')
 enqueue(c,email,'Other Garments: '+('Password reset' if purpose=='reset' else 'Verify email'),f'Use this single-use link: {base}/?{purpose}={token}\nExpires in {lifetime//3600} hour(s). Ignore if not requested.')
def unavailable(p):
 if p.get('sold') or p.get('stock')==0:return True
 matrix=p.get('color_stock') or {}; variants=p.get('variants') or {}
 if matrix:return not any(n>0 for vals in matrix.values() for n in vals.values())
 if variants and set(p.get('sizes',[]))<=set(variants):return not any(n>0 for n in variants.values())
 return False

def colors(p): return list(p.get('color_stock') or {}) or [p['color']]
def line_stock(p,size,color):
 if p.get('color_stock'): return p['color_stock'].get(color,{}).get(size,0)
 return p.get('variants',{}).get(size,p.get('stock'))
def adjust_stock(p,item,direction):
 size=item['size']; color=item.get('color',p['color']); qty=item['qty']; matrix=p.get('color_stock')
 if matrix:
  assert color in matrix and size in matrix[color] and matrix[color][size]+direction*qty>=0
  matrix[color][size]+=direction*qty
  p['stock']=sum(sum(v.values()) for v in matrix.values()); return
 if p.get('stock') is not None:
  assert p['stock']+direction*qty>=0; p['stock']+=direction*qty
 if size in p.get('variants',{}):
  assert p['variants'][size]+direction*qty>=0; p['variants'][size]+=direction*qty

def password_hash(password,salt=None):
 salt=salt or secrets.token_hex(16)
 return salt+':'+hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),300000).hex()

class Handler(SimpleHTTPRequestHandler):
 def setup(self):
  super().setup(); self.connection.settimeout(15)
 def log_message(self,fmt,*args):
  # Do not log URL queries (which may contain recovery codes) or raw request text.
  if len(args)>=2 and isinstance(args[1],str) and args[1].isdigit():
   logging.info('%s %s',getattr(self,'command','request'),args[1])
 def end_headers(self):
  self.send_header('X-Content-Type-Options','nosniff')
  self.send_header('X-Frame-Options','DENY')
  self.send_header('Referrer-Policy','no-referrer')
  self.send_header('Permissions-Policy','camera=(), microphone=(), geolocation=()')
  form_targets=" 'self' https://sandbox.payfast.co.za https://www.payfast.co.za" if payfast.mode()!='demo' else " 'self'"
  self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action"+form_targets)
  if urlsplit(self.path).path.startswith('/api/') or urlsplit(self.path).path.endswith('.html') or urlsplit(self.path).path=='/' or urlsplit(self.path).path.endswith(('.js','.css')):self.send_header('Cache-Control','no-store')
  if urlsplit(self.path).path.startswith('/images/'):self.send_header('Cache-Control','public, max-age=3600, must-revalidate')
  super().end_headers()
 def sendjson(self,data,status=200,cookie=None):
  if getattr(self,'defer',False):
   self.response=(data,status,cookie); return
  body=json.dumps(data).encode(); self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(body)));
  if cookie:self.send_header('Set-Cookie',cookie+('; Secure' if HTTPS and not ADMIN_MODE and '; Secure' not in cookie else ''))
  self.end_headers(); self.wfile.write(body)
 def token(self): return self.cookie(ADMIN_COOKIE)
 def admin(self):
  if not ADMIN_MODE:return False
  now=time.time(); key=token_digest(self.token())
  with session_lock:
   for k,(until,idle) in list(sessions.items()):
    if min(until,idle)<=now:sessions.pop(k,None)
   if key not in sessions:return False
   until,_=sessions[key];sessions[key]=(until,now+ADMIN_IDLE);return True
 def host_ok(self):
  hosts=self.headers.get_all('Host',[])
  return len(hosts)==1 and hosts[0] in ([LOCAL_HOST] if ADMIN_MODE else ALLOWED_STORE_HOSTS)
 def image_path(self,path):return bool(re.fullmatch(r'/images/[0-9]+\.webp',path))
 def cookie(self,name):
  return next((x.strip().split('=',1)[1] for x in self.headers.get('Cookie','').split(';') if x.strip().startswith(name+'=')), '')
 def customer(self):
  token=self.cookie('ogc')
  if not token:return ''
  with db() as c:
   row=c.execute('SELECT email FROM customer_sessions WHERE hash=? AND expires>?',(token_digest(token),time.time())).fetchone()
   return row[0] if row else ''
 def redirect(self,url,cookies=()):
  self.send_response(303);self.send_header('Location',url);self.send_header('Cache-Control','no-store')
  for cookie in cookies:self.send_header('Set-Cookie',cookie)
  self.send_header('Content-Length','0');self.end_headers()
 def social_start(self,provider,query):
  if not permitted(self.client_address[0],'/auth/start'):return self.send_error(429)
  if provider not in auth.PROVIDERS or not auth.configured(provider,PORT):return self.redirect('/?auth_error=unavailable')
  try:
   url,browser=auth.start(provider,PORT,query.get('checkout',['0'])[0]=='1')
   self.redirect(url,['ogflow='+browser+'; HttpOnly; Path=/auth/; Max-Age=600; SameSite='+('None; Secure' if provider=='apple' else 'Lax'+('; Secure' if HTTPS else ''))])
  except Exception:self.redirect('/?auth_error=failed')
 def social_callback(self,provider,values):
  clear='ogflow=; HttpOnly; Path=/auth/; Max-Age=0; SameSite='+('None; Secure' if provider=='apple' else 'Lax'+('; Secure' if HTTPS else ''))
  checkout=False
  try:
   if not auth.configured(provider,PORT) or not permitted(self.client_address[0],'/auth/callback'):raise ValueError('Provider unavailable')
   flow=auth.consume(provider,values.get('state',[''])[0],self.cookie('ogflow'));checkout=flow['checkout']
   if values.get('error'):return self.redirect('/?auth_error=cancelled'+('&checkout=1' if checkout else ''),[clear])
   claims=auth.exchange(provider,PORT,values['code'][0],flow)
   with db() as c:
    c.execute('BEGIN IMMEDIATE');email=social_account(c,provider,claims)
    old=self.cookie('ogc')
    if old:c.execute('DELETE FROM customer_sessions WHERE hash=?',(token_digest(old),))
    cookie=session_cookie(c,email)
   self.redirect('/?auth=success'+('&checkout=1' if checkout else ''),[clear,cookie])
  except Exception as e:
   error='existing' if isinstance(e,ValueError) and str(e).startswith('Existing account:') else 'failed'
   self.redirect('/?auth_error='+error+('&checkout=1' if checkout else ''),[clear])
 def do_HEAD(self):
  self.send_error(405)
 def list_directory(self,path):
  self.send_error(403)
  return None
 def do_GET(self):
  path=urlsplit(self.path).path
  if path=='/healthz' and not ADMIN_MODE:return self.sendjson({'ok':True,'service':'other-garments-api'})
  if not self.host_ok():return self.send_error(403,'Invalid host')
  if ADMIN_MODE:
   if path not in ADMIN_GET and path not in ADMIN_STATIC:return self.send_error(404)
   if path=='/':self.path='/admin.html';path='/admin.html'
   if path in ADMIN_STATIC:return super().do_GET()
  else:
   if path=='/healthz':return self.sendjson({'ok':True,'service':'other-garments-api'})
   if re.fullmatch(r'/api/media/[0-9]+\.webp',path):
    filename=path.rsplit('/',1)[-1]
    file=UPLOADS/filename
    if not file.is_file():file=ROOT/'images'/filename
    if not file.is_file():return self.send_error(404)
    size=file.stat().st_size
    self.send_response(200);self.send_header('Content-Type','image/webp');self.send_header('Content-Length',str(size));self.send_header('Cache-Control','public, max-age=60');self.end_headers()
    with file.open('rb') as stream:shutil.copyfileobj(stream,self.wfile)
    return
   if path in STORE_STATIC or self.image_path(path):return super().do_GET()
   if path not in STORE_GET and not re.fullmatch(r'/api/media/[0-9]+\.webp',path):return self.send_error(404)
  if path in ('/auth/google/start' ,'/auth/apple/start'):return self.social_start(path.split('/')[2],parse_qs(urlsplit(self.path).query))
  if path=='/auth/google/callback':return self.social_callback('google',parse_qs(urlsplit(self.path).query))
  if path=='/api/auth/config':return self.sendjson({'google':auth.configured('google',PORT),'apple':auth.configured('apple',PORT),'email_configured':bool(os.getenv('OG_SMTP_HOST') and os.getenv('OG_SMTP_FROM'))})
  with db() as c:
   if path=='/api/customer':
    email=self.customer()
    if not email:return self.sendjson({'error':'Login required'},401)
    profile=json.loads(c.execute('SELECT profile FROM customers WHERE email=?',(email,)).fetchone()[0]); orders=[o for r in c.execute('SELECT data FROM orders') if (o:=json.loads(r[0])).get('customer')==email]; return self.sendjson({'email':email,'profile':profile,'orders':orders,'verified':bool(c.execute('SELECT verified FROM customers WHERE email=?',(email,)).fetchone()[0])})
   if path=='/api/reviews': return self.sendjson([dict(r) for r in c.execute('SELECT product,rating,body FROM reviews WHERE approved=1')])
   if path=='/api/products': return self.sendjson([dict(p,sold=unavailable(p)) for r in c.execute('SELECT data FROM products') if not (p:=json.loads(r['data'])).get('archived')])
   if path=='/api/settings': return self.sendjson({'banner': setting(c,'banner','')})
   if path=='/api/payment/config':return self.sendjson({'mode':payfast.mode(), 'enabled':payfast.mode()!='demo'})
   if path=='/api/admin/audit' and self.admin():return self.sendjson([dict(r) for r in c.execute('SELECT action,created FROM admin_audit ORDER BY id DESC LIMIT 100')])
   if path=='/api/admin/catalogue' and self.admin(): return self.sendjson([json.loads(r[0]) for r in c.execute('SELECT data FROM products')])
   if path=='/api/admin/settings' and self.admin(): return self.sendjson({'banner':setting(c,'banner',''),'codes':setting(c,'codes',{})})
   if path=='/api/admin/reviews' and self.admin(): return self.sendjson([dict(r) for r in c.execute('SELECT * FROM reviews')])
   if path=='/api/admin/analytics' and self.admin():
    orders=[json.loads(r[0]) for r in c.execute('SELECT data FROM orders')]; counts={}; units={}
    for o in orders:
     counts[o['status']]=counts.get(o['status'],0)+1
     if o['status']!='Cancelled':
      for i in o['items']: units[i['name']]=units.get(i['name'],0)+i['qty']
    return self.sendjson({'statuses':counts,'top':sorted(units.items(),key=lambda x:-x[1])[:8],'queued':c.execute('SELECT COUNT(*) FROM mail_queue WHERE sent=0').fetchone()[0],'verified_revenue':0})
   if path=='/api/admin/orders': return self.sendjson([json.loads(r['data']) for r in c.execute('SELECT data FROM orders')]) if self.admin() else self.sendjson({'error':'Login required'},401)
  if path.startswith('/api/admin/') and not self.admin(): return self.sendjson({'error':'Login required'},401)
  if path.startswith('/api/'):return self.sendjson({'error':'Not found'},404)
  self.send_error(404)
 def do_POST(self):
  if not self.host_ok():return self.send_error(403,'Invalid host')
  path=urlsplit(self.path).path
  if path=='/api/payment/payfast/itn' and not ADMIN_MODE:
   return self.handle_payfast_itn()
  if path not in (ADMIN_POST if ADMIN_MODE else STORE_POST):return self.send_error(404)
  if ADMIN_MODE and self.headers.get('Origin') not in (None,LOCAL_ORIGIN):return self.sendjson({'error':'Invalid admin origin'},403)
  if path=='/auth/apple/callback':
   try:
    n=int(self.headers.get('Content-Length','0')); assert 0<n<=20000 and not self.headers.get('Transfer-Encoding') and self.headers.get_content_type()=='application/x-www-form-urlencoded'
    return self.social_callback('apple',parse_qs(self.rfile.read(n).decode(),max_num_fields=20))
   except (ValueError,AssertionError,UnicodeError):return self.send_error(400)
  self.defer=True; self.response=None
  try:
   self.handle_post()
  except sqlite3.Error:
   logging.exception('Database operation failed'); self.response=({'error':'Database busy or unavailable. Please retry.'},503,None)
  except (OSError,TimeoutError):
   self.response=({'error':'Request could not be completed. Please retry.'},503,None)
  finally:self.defer=False
  if self.response:self.sendjson(*self.response)
 def handle_payfast_itn(self):
  # Server-to-server callback; browser return_url never marks an order paid.
  if not self.host_ok() or payfast.mode()=='demo':return self.send_error(404)
  if payfast.mode()=='live':
   # Only the trusted localhost reverse proxy can send X-Forwarded-For.
   peer=self.client_address[0]
   source=self.headers.get('X-Forwarded-For','').split(',')[0].strip() if peer in ('127.0.0.1','::1') else peer
   if not payfast.valid_source(source):return self.send_error(403,'Unrecognised Payfast source')
  try:
   if self.headers.get('Transfer-Encoding') or self.headers.get_content_type()!='application/x-www-form-urlencoded':return self.send_error(415)
   n=int(self.headers.get('Content-Length','0'))
   if not (0<n<=25000):return self.send_error(413)
   pairs=parse_qsl(self.rfile.read(n).decode('utf-8'),keep_blank_values=True,max_num_fields=100)
   if len({k for k,v in pairs})!=len(pairs):return self.send_error(400)
   fields=dict(pairs);oid=fields.get('m_payment_id','')
   if not re.fullmatch(r'[0-9a-f]{12}',oid):return self.send_error(400)
   with db() as c:
    c.execute('BEGIN IMMEDIATE')
    row=c.execute('SELECT data FROM orders WHERE id=?',(oid,)).fetchone()
    if not row:return self.send_error(404)
    order=json.loads(row[0]);existing=order.get('payfast_payment_id','')
    if existing and existing!=fields.get('pf_payment_id',''):
     return self.send_error(409)
    if order.get('payment') not in ('PAYFAST_PENDING','PAYFAST_SANDBOX_PENDING','PAYFAST_EXPIRED','PAID_SANDBOX','PAID','PAYFAST_REVIEW'):
     return self.send_error(409)
    if not payfast.verify_notification(fields,pairs,expected_amount=order['total'],order_id=oid):
     return self.send_error(400,'Payment could not be verified')
    if not existing:
     duplicate=any(json.loads(r[0]).get('payfast_payment_id')==fields['pf_payment_id'] for r in c.execute('SELECT data FROM orders'))
     if duplicate:return self.send_error(409)
    if order.get('payment') not in ('PAID','PAID_SANDBOX','PAYFAST_REVIEW'):
     if order.get('status')=='Cancelled' or (order.get('payment_expires',time.time()+1)<time.time()):
      order['payment']='PAYFAST_REVIEW'
      order['payment_note']='Payment confirmed after checkout expired or cancellation. Manual reconciliation/refund required.'
     else:order['payment']='PAID_SANDBOX' if payfast.mode()=='sandbox' else 'PAID'
     order['payfast_payment_id']=fields['pf_payment_id']
     order['paid_at']=time.time()
     c.execute('UPDATE orders SET data=? WHERE id=?',(json.dumps(order),oid))
     if order['payment']=='PAYFAST_REVIEW':
      enqueue(c,order['contact_email'],'Other Garments: payment being reviewed',f'Payment recorded for order {oid}, but checkout expired. Contact the store. Do not place a duplicate order until reviewed.')
     else:enqueue(c,order['contact_email'],'Other Garments: payment confirmed',f'Payment confirmed for order {oid}. Order fulfilment will follow.')
   self.send_response(200);self.send_header('Content-Length','0');self.end_headers()
  except (ValueError,UnicodeError,sqlite3.Error,TimeoutError,OSError):
   logging.exception('Payfast ITN failed validation or database processing')
   self.send_error(503)
 def handle_post(self):
  try:
   if self.headers.get('Origin') not in ((None,LOCAL_ORIGIN) if ADMIN_MODE else (None,LOCAL_ORIGIN,PUBLIC_URL)): return self.sendjson({'error':'Invalid origin'},403)
   path=urlsplit(self.path).path
   if path not in ('/api/login','/api/logout','/api/customer/register','/api/customer/login','/api/customer/logout','/api/customer/forgot','/api/customer/resend','/api/customer/reset','/api/customer/verify','/api/customer/profile','/api/customer/password','/api/restock','/api/customer/review','/api/track','/api/orders','/api/quote','/api/payment/start','/api/admin/product','/api/admin/order','/api/admin/settings','/api/admin/review'):return self.sendjson({'error':'Not found'},404)
   if not permitted(self.client_address[0],path):return self.sendjson({'error':'Too many requests. Please wait one minute.'},429)
   if self.headers.get_content_type()!='application/json':return self.sendjson({'error':'JSON required'},415)
   if self.headers.get('Transfer-Encoding'):return self.sendjson({'error':'Unsupported encoding'},400)
   n=int(self.headers.get('Content-Length',0));
   if not 0<n<(8000000 if path=='/api/admin/product' and self.admin() else 200000):return self.sendjson({'error':'Invalid request size'},413)
   data=json.loads(self.rfile.read(n)); assert isinstance(data,dict)
   with db() as c:
    if path in ('/api/customer/forgot','/api/customer/resend'):
     email=self.customer() if path.endswith('resend') else str(data.get('email','')).strip().lower()
     if valid_email(email) and c.execute('SELECT 1 FROM customers WHERE email=?',(email,)).fetchone(): issue_token(c,email,'verify' if path.endswith('resend') else 'reset')
     return self.sendjson({'ok':True})
    if path in ('/api/customer/reset','/api/customer/verify'):
     purpose=path.rsplit('/',1)[1]; token=str(data.get('token','')); c.execute('BEGIN IMMEDIATE'); row=c.execute('SELECT email FROM account_tokens WHERE hash=? AND purpose=? AND expires>?',(token_digest(token),purpose,time.time())).fetchone()
     if not row:return self.sendjson({'error':'Invalid or expired link'},400)
     email=row[0]
     if purpose=='reset':
      password=str(data.get('password','')); assert 12<=len(password)<=128
      c.execute('UPDATE customers SET password=? WHERE email=?',(password_hash(password),email))
      c.execute('DELETE FROM customer_sessions WHERE email=?',(email,))
     else:c.execute('UPDATE customers SET verified=1 WHERE email=?',(email,))
     c.execute('DELETE FROM account_tokens WHERE email=? AND purpose=?',(email,purpose)); return self.sendjson({'ok':True})
    if path=='/api/restock':
     email=self.customer() or str(data.get('email','')).strip().lower(); pid=str(data.get('product','')); assert valid_email(email) and data.get('consent') is True
     row=c.execute('SELECT data FROM products WHERE id=?',(pid,)).fetchone(); assert row
     product=json.loads(row[0]); assert not product.get('archived')
     if not unavailable(product):return self.sendjson({'error':'This product is currently available.'},409)
     c.execute('INSERT OR IGNORE INTO restock_alerts VALUES (?,?)',(email,pid)); return self.sendjson({'ok':True})
    if path=='/api/customer/password':
     email=self.customer()
     if not email:return self.sendjson({'error':'Login required'},401)
     current=str(data.get('current','')); new=str(data.get('password','')); assert 12<=len(new)<=128 and len(current)<=128
     row=c.execute('SELECT password FROM customers WHERE email=?',(email,)).fetchone(); assert row
     if not hmac.compare_digest(row[0],password_hash(current,row[0].split(':')[0])):return self.sendjson({'error':'Current password is incorrect'},403)
     c.execute('UPDATE customers SET password=? WHERE email=?',(password_hash(new),email)); c.execute("DELETE FROM account_tokens WHERE email=? AND purpose='reset'",(email,))
     c.execute('DELETE FROM customer_sessions WHERE email=?',(email,))
     return self.sendjson({'ok':True},cookie='ogc=; Max-Age=0; HttpOnly; SameSite=Lax; Path=/')
    if path=='/api/track':
     r=c.execute('SELECT data FROM orders WHERE id=?',(str(data.get('id','')),)).fetchone(); o=json.loads(r[0]) if r else {}; token=str(data.get('token',''))
     if not o.get('tracking_hash') or not hmac.compare_digest(o['tracking_hash'],token_digest(token)):return self.sendjson({'error':'Order or private tracking code not found'},404)
     return self.sendjson({k:o.get(k,'') for k in ('id','status','courier','tracking','delivery')})
    if path in ('/api/customer/register','/api/customer/login'):
     email=str(data.get('email','')).strip().lower(); password=str(data.get('password','')); assert re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) and len(email)<=254 and 12<=len(password)<=128
     row=c.execute('SELECT password FROM customers WHERE email=?',(email,)).fetchone()
     if path.endswith('register'):
      if row:return self.sendjson({'error':'Account already exists'},409)
      name=data.get('name',''); assert isinstance(name,str) and len(name.strip())<=120 and ('name' not in data or bool(name.strip()))
      c.execute('INSERT INTO customers(email,password,profile) VALUES (?,?,?)',(email,password_hash(password),json.dumps({'name':name.strip(),'address':'','wish':[]}))); issue_token(c,email,'verify')
     elif not row or not hmac.compare_digest(row[0],password_hash(password,row[0].split(':')[0])):return self.sendjson({'error':'Invalid credentials'},401)
     old=self.cookie('ogc')
     if old:c.execute('DELETE FROM customer_sessions WHERE hash=?',(token_digest(old),))
     return self.sendjson({'ok':True},cookie=session_cookie(c,email,data.get('remember') is True))
    if path=='/api/customer/logout':
     c.execute('DELETE FROM customer_sessions WHERE hash=?',(token_digest(self.cookie('ogc')),))
     return self.sendjson({'ok':True},cookie='ogc=; Max-Age=0; HttpOnly; SameSite=Lax; Path=/')
    if path in ('/api/customer/profile','/api/customer/review'):
     email=self.customer()
     if not email:return self.sendjson({'error':'Login required'},401)
     if path.endswith('profile'):
      wish=data.get('wish'); assert wish is None or (isinstance(wish,list) and len(wish)<=1000 and all(isinstance(x,str) and x.isdigit() for x in wish))
      profile=json.loads(c.execute('SELECT profile FROM customers WHERE email=?',(email,)).fetchone()[0]); profile.update({k:str(data[k])[:300] for k in ('address','city','postal') if k in data}); 
      if wish is not None:profile['wish']=wish
      if 'name' in data:
       assert isinstance(data['name'],str) and 1<=len(data['name'].strip())<=120; profile['name']=data['name'].strip()
      c.execute('UPDATE customers SET profile=? WHERE email=?',(json.dumps(profile),email)); return self.sendjson({'ok':True})
     pid=str(data['product']); rating=data['rating']; body=str(data['body']).strip(); assert type(rating)==int and 1<=rating<=5 and 1<=len(body)<=500 and c.execute('SELECT 1 FROM products WHERE id=?',(pid,)).fetchone()
     c.execute('INSERT OR REPLACE INTO reviews(email,product,rating,body,approved) VALUES (?,?,?,?,0)',(email,pid,rating,body)); return self.sendjson({'ok':True})
    if path=='/api/login':
     if not admin_password_ok(c,data.get('password')):
      c.execute('INSERT INTO admin_audit(action,created) VALUES (?,?)',('admin login failed',time.time()));return self.sendjson({'error':'Invalid password or authenticator code'},401)
     c.execute('BEGIN IMMEDIATE'); secret=setting(c,'admin_totp_secret',None)
     step=matching_step(secret,data.get('code')) if secret else None
     if step is None or step<=setting(c,'admin_totp_last',-1):
      c.execute('INSERT INTO admin_audit(action,created) VALUES (?,?)',('admin login failed',time.time()));return self.sendjson({'error':'Invalid or reused authenticator code. Wait for a new code.'},401)
     c.execute('INSERT OR REPLACE INTO config VALUES (?,?)',('admin_totp_last',json.dumps(step)))
     c.execute('INSERT INTO admin_audit(action,created) VALUES (?,?)',('admin login success',time.time()))
     token=secrets.token_urlsafe(32);now=time.time()
     with session_lock:
      sessions.pop(token_digest(self.token()),None);sessions[token_digest(token)]=(now+ADMIN_MAX,now+ADMIN_IDLE)
     return self.sendjson({'ok':True},cookie=ADMIN_COOKIE+'='+token+'; HttpOnly; SameSite=Strict; Path=/')
    if path=='/api/logout':
     with session_lock:sessions.pop(token_digest(self.token()),None)
     c.execute('INSERT INTO admin_audit(action,created) VALUES (?,?)',('admin logout',time.time()))
     return self.sendjson({'ok':True},cookie=ADMIN_COOKIE+'=; Max-Age=0; Path=/; HttpOnly; SameSite=Strict')
    if path=='/api/payment/start':
     if payfast.mode()=='demo':return self.sendjson({'error':'Payfast is not configured'},409)
     oid=str(data.get('id',''))
     token=str(data.get('tracking_code',''))
     row=c.execute('SELECT data FROM orders WHERE id=?',(oid,)).fetchone()
     order=json.loads(row[0]) if row else {}
     if not order.get('tracking_hash') or not hmac.compare_digest(order['tracking_hash'],token_digest(token)):
      return self.sendjson({'error':'Order not found'},404)
     if order.get('status')!='Pending' or order.get('payment') not in ('PAYFAST_PENDING','PAYFAST_SANDBOX_PENDING'):
      return self.sendjson({'error':'This order is no longer eligible for checkout'},409)
     return self.sendjson({'payfast_form':payfast.checkout_form(order,PUBLIC_URL)})
    if path in ('/api/orders','/api/quote'):
     c.execute('BEGIN IMMEDIATE'); seen=set(); account=self.customer(); mode=data.get('checkout_mode','auto'); assert mode in ('guest','account','auto')
     if mode=='account' and not account:return self.sendjson({'error':'Your account session expired. Sign in again or continue as guest.'},401)
     if mode=='guest':account=''
     request_key=str(data.get('request_id','')); fingerprint=token_digest(json.dumps({k:v for k,v in data.items() if k!='request_id'},sort_keys=True)+account)
     if path=='/api/orders':
      assert re.fullmatch(r'[a-f0-9]{32,64}',request_key)
      prior=c.execute('SELECT fingerprint,response FROM checkout_requests WHERE key=?',(token_digest(request_key),)).fetchone()
      if prior:
       if prior['fingerprint']!=fingerprint:return self.sendjson({'error':'Checkout request changed. Try again.'},409)
       return self.sendjson(json.loads(prior['response']),200)
     reserved_total,reserved_variant=reserved(c)
     items=data['items']; delivery=data['delivery']; assert delivery in ('courier','collection') and 0<len(items)<=100
     total=0; lines=[]; counts={}; sizecounts=collections.Counter()
     for item in items:
      r=c.execute('SELECT data FROM products WHERE id=?',(str(item['id']),)).fetchone(); assert r is not None
      p=json.loads(r[0]); qty=item['qty']; color=item.get('color',p['color']); assert color in colors(p); key=(p['id'],item['size'],color); assert key not in seen and not p.get('archived'); seen.add(key); assert type(qty)==int and 1<=qty<=99 and item['size'] in p['sizes'] and valid_price(p.get('price')) and not p.get('sold')
      counts[p['id']]=counts.get(p['id'],0)+qty
      if p.get('stock') is not None: assert counts[p['id']]+reserved_total[p['id']]<=p['stock']
      available=line_stock(p,item['size'],color)
      if available is not None:
       if p.get('color_stock'): held=reserved_variant[p['id'],item['size'],color]+(reserved_variant[p['id'],item['size'],None] if color==p['color'] else 0)
       else: held=sum(n for (pid,sz,col),n in reserved_variant.items() if pid==p['id'] and sz==item['size']) if item['size'] in p.get('variants',{}) else reserved_total[p['id']]
       assert qty+held<=available
      total+=round(p['price']*100)*qty; lines.append({'id':p['id'],'name':p['name'],'size':item['size'],'color':color,'qty':qty,'unit_price':p['price']})
     code=str(data.get('code','')).upper().strip(); codes=setting(c,'codes',{}); assert not code or code in codes
     subtotal=total; total=round(total*(100-codes.get(code,0))/100); fee=0 if delivery=='collection' or total>80000 else 9900
     quote={'subtotal':subtotal/100,'discount':(subtotal-total)/100,'delivery_fee':fee/100,'total':(total+fee)/100}
     if path=='/api/quote':return self.sendjson(quote)
     if data.get('expected_total')!=quote['total']:return self.sendjson({'error':'Total changed. Review the refreshed quote before placing the order.'},409)
     oid=secrets.token_hex(6); order={'id':oid,'items':lines,**quote,'delivery':delivery,'status':'Pending','payment':'TEST — unpaid','code':code,'customer':account}; email=account or str(data.get('email','')).strip().lower(); assert valid_email(email)
     contact={k:str(data.get(k,'')).strip()[:300] for k in ('name','phone','address','city','postal','payment_method')}; assert contact['name'] and contact['phone'] and (delivery=='collection' or all(contact[k] for k in ('address','city','postal')))
     assert contact['payment_method'] in ('card','instant_eft','eft','cod')
     if payfast.mode()!='demo':assert contact['payment_method'] in ('card','instant_eft')
     if contact['payment_method']=='cod':assert False,'COD not configured'
     if delivery=='collection':contact.update(address='',city='',postal='')
     if payfast.mode()!='demo':
      order['payment']='PAYFAST_SANDBOX_PENDING' if payfast.mode()=='sandbox' else 'PAYFAST_PENDING'
      order['payment_expires']=time.time()+1800
     token=secrets.token_urlsafe(24); order['tracking_hash']=token_digest(token); order['contact_email']=email; order['contact']=contact; order['created_at']=time.time(); c.execute('INSERT INTO orders VALUES (?,?)',(oid,json.dumps(order)))
     if payfast.mode()=='demo':enqueue(c,email,'Other Garments: test order '+oid,f'Test order {oid} saved. No payment taken. Private tracking code: {token}')
     else:enqueue(c,email,'Other Garments: order pending payment '+oid,f'Order {oid} placed and awaiting secure payment confirmation. Private tracking code: {token}')
     result={k:v for k,v in order.items() if k not in ('tracking_hash','contact','contact_email','customer')}; result['tracking_code']=token
     if payfast.mode()!='demo':result['payfast_form']=payfast.checkout_form(order,PUBLIC_URL)
     c.execute('INSERT INTO checkout_requests VALUES (?,?,?,?)',(token_digest(request_key),fingerprint,json.dumps(result),time.time())); return self.sendjson(result,201)
    if not self.admin(): return self.sendjson({'error':'Login required'},401)
    if path=='/api/admin/review':
     assert data.get('action') in ('approve','hide','delete'); args=(str(data['email']),str(data['product']))
     if data['action']=='delete':c.execute('DELETE FROM reviews WHERE email=? AND product=?',args)
     else:c.execute('UPDATE reviews SET approved=? WHERE email=? AND product=?',(int(data['action']=='approve'),*args))
     c.execute('INSERT INTO admin_audit(action,created) VALUES (?,?)',(path,time.time())); return self.sendjson({'ok':True})
    if path=='/api/admin/settings':
     banner=str(data.get('banner',''))[:180]; codes=data.get('codes',{}); assert isinstance(codes,dict) and all(re.fullmatch('[A-Z0-9-]{1,24}',k) and type(v)==int and 1<=v<=90 for k,v in codes.items());
     for k,v in [('banner',banner),('codes',codes)]: c.execute('INSERT OR REPLACE INTO config VALUES (?,?)',(k,json.dumps(v)))
     c.execute('INSERT INTO admin_audit(action,created) VALUES (?,?)',(path,time.time())); return self.sendjson({'ok':True})
    if path=='/api/admin/product':
     c.execute('BEGIN IMMEDIATE'); pid=str(data.get('id') or secrets.randbelow(900000000)+100000000); assert pid.isdigit(); r=c.execute('SELECT data FROM products WHERE id=?',(pid,)).fetchone(); p=json.loads(r[0]) if r else {'id':pid,'original':None};
     was_out=unavailable(p) or bool(p.get('archived'))
     for k in ('name','category','color'):
      if k in data: assert isinstance(data[k],str) and re.fullmatch(r"[\w .&'/-]{1,100}",data[k]); p[k]=data[k]
     assert all(k in p for k in ('name','category','color')); price=data['price']; stock=data['stock']; assert valid_price(price); assert stock is None or type(stock)==int and 0<=stock<=100000
     variants=data.get('variants',{}); assert isinstance(variants,dict) and all(re.fullmatch('[A-Za-z0-9 -]{1,20}',k) and type(v)==int and 0<=v<=100000 for k,v in variants.items()); sizes=data.get('sizes',p.get('sizes',[])); assert sizes and all(re.fullmatch('[A-Za-z0-9 -]{1,20}',k) for k in sizes); assert set(variants)<=set(sizes)
     matrix=data.get('color_stock',p.get('color_stock',{})); assert isinstance(matrix,dict) and len(matrix)<=40
     assert all(re.fullmatch(r'[\w -]{1,30}',color) and isinstance(values,dict) and set(values)<=set(sizes) and all(type(v)==int and 0<=v<=100000 for v in values.values()) for color,values in matrix.items())
     # Do not change the inventory structure while deducted orders may need to be restored.
     if matrix.keys()!=(p.get('color_stock') or {}).keys() or any(set(v)!=set(p.get('color_stock',{}).get(k,{})) for k,v in matrix.items()):
      assert not any(o.get('deducted') and o.get('status') not in ('Delivered','Collected') and any(i.get('id')==pid for i in o['items']) for row in c.execute('SELECT data FROM orders') if (o:=json.loads(row[0])))
     if matrix: stock=sum(sum(v.values()) for v in matrix.values()); variants={}
     held,held_variants=reserved(c)
     if stock is not None:assert stock>=held[pid]
     for (held_pid,sz,col),number in held_variants.items():
      if held_pid!=pid:continue
      assert sz in sizes
      if matrix:assert matrix.get(col or p['color'],{}).get(sz,0)>=number
      elif sz in variants:assert variants[sz]>=sum(n for (i,z,_),n in held_variants.items() if i==pid and z==sz)
     p['color_stock']=matrix
     if pid=='83' and not p.get('image_replaced') and not data.get('archived') and not data.get('image'):return self.sendjson({'error':'Upload a correct product image before restoring this listing.'},400)
     if data.get('image'):
      p['image_replaced']=True
      raw=base64.b64decode(data['image'],validate=True); assert check_webp(raw); temp=UPLOADS/f'.{pid}-{secrets.token_hex(4)}.tmp'; temp.write_bytes(raw); os.replace(temp,UPLOADS/f'{pid}.webp')
     assert (UPLOADS/f'{pid}.webp').exists() or (ROOT/'images'/f'{pid}.webp').exists(); p.update(price=price,original=p.get('original') if valid_price(p.get('original')) and p['original']>price else None,stock=stock,sold=bool(data['sold']) or stock==0,sizes=sizes,variants=variants,archived=bool(data.get('archived'))); c.execute('INSERT OR REPLACE INTO products VALUES (?,?)',(pid,json.dumps(p)))
     if was_out and not p.get('archived') and not unavailable(p):
      for alert in c.execute('SELECT email FROM restock_alerts WHERE product=?',(pid,)).fetchall():
       enqueue(c,alert[0],'Other Garments: Back in stock',f"{p['name']} is available again. Check current sizes and availability: {os.environ.get('OG_PUBLIC_URL',f'http://localhost:{STORE_PORT}').rstrip('/')}/product.html?id={pid}")
      c.execute('DELETE FROM restock_alerts WHERE product=?',(pid,))
     c.execute('INSERT INTO admin_audit(action,created) VALUES (?,?)',(path,time.time())); return self.sendjson(p)
    if path=='/api/admin/order':
     c.execute('BEGIN IMMEDIATE'); assert data['status'] in ('Pending','Processing','Shipped','Delivered','Cancelled','Ready for collection','Collected'); r=c.execute('SELECT data FROM orders WHERE id=?',(data['id'],)).fetchone(); assert r; order=json.loads(r[0]);
     transitions={'Pending':{'Processing','Cancelled'},'Processing':{'Shipped','Ready for collection','Cancelled'},'Shipped':{'Delivered'},'Ready for collection':{'Collected','Cancelled'},'Delivered':set(),'Collected':set(),'Cancelled':set()}
     assert data['status']==order['status'] or data['status'] in transitions.get(order['status'],set())
     if payfast.mode()!='demo' and order.get('payment') in ('PAYFAST_PENDING','PAYFAST_SANDBOX_PENDING','PAYFAST_EXPIRED','PAYFAST_REVIEW') and data['status'] not in ('Pending','Cancelled'):
      return self.sendjson({'error':'The gateway has not verified this payment. Do not fulfil the order.'},409)
     if data['status'] in ('Shipped','Delivered'):assert order['delivery']=='courier'
     if data['status'] in ('Ready for collection','Collected'):assert order['delivery']=='collection'
     if data['status'] not in ('Pending','Cancelled') and not order.get('deducted'):
      for item in order['items']:
       assert item.get('id'); p=json.loads(c.execute('SELECT data FROM products WHERE id=?',(item['id'],)).fetchone()[0]); qty=item['qty']; size=item['size']; assert not p.get('sold') and not p.get('archived'); assert p.get('stock') is not None or size in p.get('variants',{}); adjust_stock(p,item,-1)
       c.execute('UPDATE products SET data=? WHERE id=?',(json.dumps(p),p['id']))
      order['deducted']=True
     if data['status']=='Cancelled' and order.get('deducted'):
      for item in order['items']:
       p=json.loads(c.execute('SELECT data FROM products WHERE id=?',(item['id'],)).fetchone()[0]); qty=item['qty']; size=item['size'];
       adjust_stock(p,item,1)
       c.execute('UPDATE products SET data=? WHERE id=?',(json.dumps(p),p['id']))
      order['deducted']=False
     changed=order['status']!=data['status'] or order.get('tracking','')!=str(data.get('tracking',''))[:100]; order.update(status=data['status'],tracking=str(data.get('tracking',''))[:100],courier=str(data.get('courier',''))[:50]); c.execute('UPDATE orders SET data=? WHERE id=?',(json.dumps(order),data['id']));
     if changed: enqueue(c,order.get('contact_email') or order.get('customer'),'Other Garments: test order update',f"Order {order['id']}: {order['status']}. Courier: {order.get('courier','')}. Tracking: {order.get('tracking','')}.")
     c.execute('INSERT INTO admin_audit(action,created) VALUES (?,?)',(path,time.time())); return self.sendjson(order)
   self.sendjson({'error':'Not found'},404)
  except (ValueError,KeyError,TypeError,AssertionError,OverflowError): self.sendjson({'error':'Invalid request or unavailable product'},400)
if __name__=='__main__':
 if ADMIN_MODE:enroll_admin()
 print(f'OTHER GARMENTS LAUNCH CANDIDATE | {"PRIVATE ADMIN" if ADMIN_MODE else "STOREFRONT"} | Open {LOCAL_ORIGIN} — payment mode: {payfast.mode()}',flush=True)
 ThreadingHTTPServer((args.host,PORT),Handler).serve_forever()
