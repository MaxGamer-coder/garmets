"""Server-only OAuth configuration, authorization code flow and identity verification."""
import os, json, time, secrets, hashlib, base64, hmac, threading
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
try:
 import jwt
 from cryptography.hazmat.primitives import serialization
except ImportError:
 jwt=None

# Explicitly load local settings, never serve this file. Environment overrides local values.
config_file=Path(__file__).with_name('auth.local.json')
if config_file.exists():
 for key,value in json.loads(config_file.read_text(encoding='utf-8')).items():
  if key.startswith('OG_') and isinstance(value,str):os.environ.setdefault(key,value)

PROVIDERS={
 'google':('https://accounts.google.com/o/oauth2/v2/auth','https://oauth2.googleapis.com/token','https://www.googleapis.com/oauth2/v3/certs','https://accounts.google.com'),
 'apple':('https://appleid.apple.com/auth/authorize','https://appleid.apple.com/auth/token','https://appleid.apple.com/auth/keys','https://appleid.apple.com')}
flows={}; lock=threading.Lock()
def public_url(port):
 url=os.environ.get('OG_PUBLIC_URL',f'http://localhost:{port}').rstrip('/')
 p=urlsplit(url)
 if not p.hostname or p.username or p.password or p.path or p.query or p.fragment or not (p.scheme=='https' or (p.scheme=='http' and p.hostname in ('localhost','127.0.0.1'))):raise ValueError('OG_PUBLIC_URL must be an HTTPS origin or localhost HTTP origin')
 return url

def configured(provider,port):
 if jwt is None:return False
 if provider=='google':return bool(os.getenv('OG_GOOGLE_CLIENT_ID') and os.getenv('OG_GOOGLE_CLIENT_SECRET'))
 if provider=='apple':
  key=os.getenv('OG_APPLE_KEY_FILE','')
  return bool(public_url(port).startswith('https://') and all(os.getenv('OG_APPLE_'+k) for k in ('CLIENT_ID','TEAM_ID','KEY_ID','KEY_FILE')) and Path(key).is_file())
 return False

def redirect_uri(provider,port):return public_url(port)+'/auth/'+provider+'/callback'
def client_id(provider):return os.environ['OG_'+provider.upper()+'_CLIENT_ID']
def client_secret(provider):
 if provider=='google':return os.environ['OG_GOOGLE_CLIENT_SECRET']
 now=int(time.time());return jwt.encode({'iss':os.environ['OG_APPLE_TEAM_ID'],'iat':now,'exp':now+600,'aud':'https://appleid.apple.com','sub':client_id(provider)},Path(os.environ['OG_APPLE_KEY_FILE']).read_text(),algorithm='ES256',headers={'kid':os.environ['OG_APPLE_KEY_ID']})
def start(provider,port,checkout):
 if not configured(provider,port):raise ValueError('Provider unavailable')
 state,nonce,browser,verifier=[secrets.token_urlsafe(32) for _ in range(4)]
 now=time.time()
 with lock:
  for k,v in list(flows.items()):
   if v['expires']<=now:flows.pop(k,None)
  if len(flows)>=1000:raise ValueError('Too many pending sign-ins')
  flows[state]={'provider':provider,'nonce':nonce,'browser':browser,'verifier':verifier,'expires':now+600,'checkout':checkout}
 params={'client_id':client_id(provider),'redirect_uri':redirect_uri(provider,port),'response_type':'code','scope':'openid email profile' if provider=='google' else 'name email','state':state,'nonce':nonce}
 if provider=='google':params.update(code_challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('='),code_challenge_method='S256')
 else:params['response_mode']='form_post'
 return PROVIDERS[provider][0]+'?'+urlencode(params),browser

def consume(provider,state,browser):
 with lock:
  flow=flows.get(state)
  if not flow or flow['provider']!=provider or flow['expires']<=time.time() or not hmac.compare_digest(flow['browser'],browser):raise ValueError('Invalid sign-in state')
  return flows.pop(state)

def json_request(url,fields=None):
 request=Request(url,data=urlencode(fields).encode() if fields is not None else None,headers={'Accept':'application/json','Content-Type':'application/x-www-form-urlencoded'})
 with urlopen(request,timeout=15) as response:return json.loads(response.read(1000000))

def verify_identity(provider,token,nonce):
 _,_,keys,issuer=PROVIDERS[provider]
 header=jwt.get_unverified_header(token)
 if header.get('alg')!='RS256':raise ValueError('Unexpected token algorithm')
 jwk=next((k for k in json_request(keys)['keys'] if k.get('kid')==header.get('kid') and k.get('kty')=='RSA'),None)
 if not jwk:raise ValueError('Unknown signing key')
 claims=jwt.decode(token,jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(jwk)),algorithms=['RS256'],audience=client_id(provider),issuer=[issuer,'accounts.google.com'] if provider=='google' else issuer,options={'require':['exp','iat','sub','iss','aud','nonce']},leeway=30)
 if not hmac.compare_digest(str(claims['nonce']),nonce):raise ValueError('Invalid identity nonce')
 if claims.get('azp') and claims['azp']!=client_id(provider):raise ValueError('Invalid authorized party')
 return claims

def exchange(provider,port,code,flow):
 fields={'grant_type':'authorization_code','client_id':client_id(provider),'client_secret':client_secret(provider),'code':code,'redirect_uri':redirect_uri(provider,port)}
 if provider=='google':fields['code_verifier']=flow['verifier']
 tokens=json_request(PROVIDERS[provider][1],fields)
 return verify_identity(provider,tokens['id_token'],flow['nonce'])
