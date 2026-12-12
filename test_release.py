import os, json, unittest, subprocess, sys, time, socket, shutil, tempfile, sqlite3, pathlib, urllib.request, urllib.error
from unittest import mock
from urllib.parse import urlencode
ROOT=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
import payfast

def free_port():
 with socket.socket() as s:
  s.bind(('127.0.0.1',0));return s.getsockname()[1]

class PaymentChecks(unittest.TestCase):
 def test_signature_deterministic_and_ordered(self):
  a=[('merchant_id','10000100'),('amount','750.00'),('item_name','Cap & Hoodie')]
  self.assertEqual(payfast.signature(a,'pass'),payfast.signature(a,'pass'))
  self.assertNotEqual(payfast.signature(a,'pass'),payfast.signature(list(reversed(a)),'pass'))
  self.assertIn('Cap+%26+Hoodie',payfast.params_string(a))
 def test_no_fake_payment_accepted(self):
  pairs=[('merchant_id','123'),('m_payment_id','a'*12),('payment_status','COMPLETE'),('pf_payment_id','z'),('amount_gross','899.00'),('signature','a'*32)]
  with mock.patch.dict(os.environ,{'OG_PAYMENT_MODE':'sandbox','OG_PAYFAST_MERCHANT_ID':'123','OG_PAYFAST_MERCHANT_KEY':'abc','OG_PAYFAST_PASSPHRASE':'secret'}):
   self.assertFalse(payfast.verify_notification(dict(pairs),pairs,expected_amount=899,order_id='a'*12))
 def test_amount_not_spoofed(self):
  with mock.patch.dict(os.environ,{'OG_PAYMENT_MODE':'sandbox','OG_PAYFAST_MERCHANT_ID':'123','OG_PAYFAST_MERCHANT_KEY':'abc','OG_PAYFAST_PASSPHRASE':'secret'}):
   pairs=[('merchant_id','123'),('m_payment_id','b'*12),('payment_status','COMPLETE'),('pf_payment_id','z'),('amount_gross','1.00')]
   pairs.append(('signature',payfast.signature(pairs,'secret')))
   self.assertFalse(payfast.verify_notification(dict(pairs),pairs,expected_amount=899,order_id='b'*12))
 def test_valid_pays_only_after_server_confirmation(self):
  with mock.patch.dict(os.environ,{'OG_PAYMENT_MODE':'sandbox','OG_PAYFAST_MERCHANT_ID':'123','OG_PAYFAST_MERCHANT_KEY':'abc','OG_PAYFAST_PASSPHRASE':'secret'}):
   pairs=[('merchant_id','123'),('m_payment_id','b'*12),('payment_status','COMPLETE'),('pf_payment_id','z'),('amount_gross','899.00')]
   pairs.append(('signature',payfast.signature(pairs,'secret')))
   class Response:
    status=200
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def read(self,n):return b'VALID'
   with mock.patch.object(payfast,'urlopen',return_value=Response()):
    self.assertTrue(payfast.verify_notification(dict(pairs),pairs,expected_amount=899,order_id='b'*12))
    self.assertFalse(payfast.verify_notification(dict(pairs),pairs,expected_amount=999,order_id='b'*12))

class StoreSmoke(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.t=tempfile.TemporaryDirectory();cls.folder=pathlib.Path(cls.t.name)
  for name in ('server.py','payfast.py','auth_config.py','pricing.py','mail_tools.py','catalogue.json','index.html','product.html','style.css','style-v115.css','app-v1161.js','customer-v115.js','visual.js','policies.html'):
   shutil.copy2(ROOT/name,cls.folder/name)
  shutil.copytree(ROOT/'images',cls.folder/'images')
  cls.port=free_port();cls.base=f'http://localhost:{cls.port}'
  env=dict(os.environ,OG_ADMIN_PASSWORD='strong-test-password-1234',OG_PAYMENT_MODE='demo')
  for key in ('OG_PUBLIC_URL','OG_PAYFAST_MERCHANT_ID','OG_PAYFAST_MERCHANT_KEY','OG_PAYFAST_PASSPHRASE'):
   env.pop(key,None)
  cls.proc=subprocess.Popen([sys.executable,str(cls.folder/'server.py'),'--port',str(cls.port)],cwd=cls.folder,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
  for i in range(80):
   if cls.proc.poll() is not None:
    raise RuntimeError('Server died '+cls.proc.stderr.read().decode())
   try:
    urllib.request.urlopen(cls.base+'/api/products',timeout=1);break
   except Exception:time.sleep(.1)
  else:raise RuntimeError('Server never started')
 @classmethod
 def tearDownClass(cls):
  cls.proc.terminate();cls.proc.wait(timeout=4);cls.proc.stderr.close();cls.t.cleanup()
 def request(self,path,body=None):
  hdr={'Content-Type':'application/json'} if body is not None else {}
  r=urllib.request.Request(self.base+path,data=json.dumps(body).encode() if body is not None else None,headers=hdr)
  try:
   with urllib.request.urlopen(r,timeout=5) as res:return res.status,res.read(),dict(res.headers)
  except urllib.error.HTTPError as e:return e.code,e.read(),dict(e.headers)
 def test_every_visible_photo_and_all_prices(self):
  status,body,_=self.request('/api/products');self.assertEqual(status,200)
  p=json.loads(body);self.assertEqual(len(p),85)
  self.assertTrue(all(600<=x['price']<=1500 for x in p))
  for item in p:
   st,raw,_=self.request('/images/'+item['id']+'.webp');self.assertEqual(st,200,item['id']);self.assertTrue(raw.startswith(b'RIFF'))
 def test_checkout_and_demo_mode(self):
  st,b,_=self.request('/api/payment/config');self.assertEqual(json.loads(b)['mode'],'demo')
  st,raw,_=self.request('/api/products');p=json.loads(raw)[0]
  item={'id':p['id'],'size':p['sizes'][0],'qty':1,'color':p['color']}
  data={'checkout_mode':'guest','items':[item],'delivery':'collection','code':''}
  status,raw,_=self.request('/api/quote',data);self.assertEqual(status,200,raw)
  quote=json.loads(raw);import secrets
  payload={**data,'request_id':secrets.token_hex(24),'email':'test@example.com','name':'Test Customer','phone':'0123456789','address':'','city':'','postal':'','payment_method':'card','expected_total':quote['total']}
  st,b,_=self.request('/api/orders',payload);self.assertEqual(st,201,b)
  order=json.loads(b);self.assertNotIn('payfast_form',order)
  st,b,_=self.request('/api/orders',payload);self.assertEqual(st,200,b);self.assertEqual(json.loads(b)['id'],order['id'])
  st,b,_=self.request('/api/payment/start',{'id':order['id'],'tracking_code':order['tracking_code']});self.assertEqual(st,409)
 def test_private_files_not_public(self):
  for path in ('/server.py','/store.sqlite3','/admin.html','/api/admin/orders','/auth.local.json','/payfast.py','/admin-v116.js'):
   st,_,_=self.request(path);self.assertEqual(st,404,path)
 def test_security_headers(self):
  st,b,headers=self.request('/');self.assertEqual(st,200);self.assertIn('Content-Security-Policy',headers)

if __name__=='__main__':unittest.main(verbosity=2)
