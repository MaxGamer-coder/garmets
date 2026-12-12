"""Payfast hosted checkout integration. Secret passphrase never leaves the server.

IMPORTANT: Only a verified ITN, independently confirmed by Payfast's own
validate endpoint, can mark an order PAID. Local tests should mock validation.
"""
import hashlib
import ipaddress
import hmac
import os
from decimal import Decimal, InvalidOperation
from urllib.parse import quote_plus, urlencode, urlsplit
from urllib.request import Request, urlopen

MODES = {'demo', 'sandbox', 'live'}
# Published Payfast source ranges (check official docs again before launch).
# Used only in LIVE mode. The remote validation request remains mandatory.
SOURCE_RANGES = tuple(ipaddress.ip_network(x) for x in (
    '197.97.145.144/28', '41.74.179.192/27', '102.216.36.0/28',
    '102.216.36.128/28', '144.126.193.139/32',
))

def valid_source(ip):
    try:
        address = ipaddress.ip_address(ip.strip())
        return any(address in network for network in SOURCE_RANGES)
    except ValueError:
        return False

PROCESS_URLS = {
    'sandbox': 'https://sandbox.payfast.co.za/eng/process',
    'live': 'https://www.payfast.co.za/eng/process',
}
VALIDATE_URLS = {
    'sandbox': 'https://sandbox.payfast.co.za/eng/query/validate',
    'live': 'https://www.payfast.co.za/eng/query/validate',
}


def mode():
    current = os.getenv('OG_PAYMENT_MODE', 'demo').strip().lower()
    if current not in MODES:
        raise RuntimeError('OG_PAYMENT_MODE must be demo, sandbox, or live')
    return current


def configured():
    return bool(os.getenv('OG_PAYFAST_MERCHANT_ID') and os.getenv('OG_PAYFAST_MERCHANT_KEY') and os.getenv('OG_PAYFAST_PASSPHRASE'))


def check_startup(public_url):
    m = mode()
    if m == 'demo':
        return
    if not configured():
        raise RuntimeError('Payfast sandbox/live mode requires merchant ID, key, and passphrase in private environment variables')
    parts = urlsplit(public_url)
    if parts.scheme != 'https' or not parts.hostname or parts.hostname in ('localhost', '127.0.0.1'):
        raise RuntimeError('Payfast mode requires an HTTPS publicly reachable OG_PUBLIC_URL for the ITN callback')
    if m == 'live' and os.getenv('OG_ENABLE_LIVE_PAYMENTS') != 'YES_I_HAVE_TESTED_SANDBOX':
        raise RuntimeError('Live checkout is locked. Set OG_ENABLE_LIVE_PAYMENTS after merchant approval, sandbox ITN tests and release review.')


def amount_string(value):
    try:
        amount = Decimal(str(value)).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        raise ValueError('Invalid amount')
    if amount <= 0 or amount > 9999999:
        raise ValueError('Amount must be positive and within supported range')
    return format(amount, '.2f')


def params_string(pairs, *, passphrase=None):
    """Signature uses supplied field order (NOT alphabetic); php urlencode equivalent."""
    data = '&'.join(f'{k}={quote_plus(str(v).strip())}' for k, v in pairs if str(v).strip() and k != 'signature')
    if passphrase:
        data += '&passphrase=' + quote_plus(passphrase.strip())
    return data


def signature(pairs, passphrase):
    return hashlib.md5(params_string(pairs, passphrase=passphrase).encode('utf-8')).hexdigest()


def checkout_form(order, public_url):
    current = mode()
    if current == 'demo':
        return None
    contact = order['contact']
    name = (contact.get('name') or 'Customer').strip().split(' ', 1)
    base = public_url.rstrip('/')
    fields = [
        ('merchant_id', os.environ['OG_PAYFAST_MERCHANT_ID']),
        ('merchant_key', os.environ['OG_PAYFAST_MERCHANT_KEY']),
        ('return_url', f'{base}/?payment=returned'),
        ('cancel_url', f'{base}/?payment=cancelled'),
        ('notify_url', os.getenv('OG_PAYFAST_NOTIFY_URL', f'{base}/api/payment/payfast/itn')),
        ('name_first', name[0][:100]),
        ('name_last', name[1][:100] if len(name) > 1 else ''),
        ('email_address', order['contact_email'][:100]),
        ('m_payment_id', order['id']),
        ('amount', amount_string(order['total'])),
        ('item_name', f"Other Garments order {order['id']}"),
    ]
    fields.append(('signature', signature(fields, os.environ['OG_PAYFAST_PASSPHRASE'])))
    return {'action': PROCESS_URLS[current], 'method': 'POST', 'fields': dict(fields), 'mode': current}


def verify_notification(fields, pairs, *, expected_amount, order_id):
    """Fail closed for every unsupported or unverifiable notification.

    Call only with parsed values from an application/x-www-form-urlencoded POST.
    Validate remotely before any local state change.
    """
    current = mode()
    if current == 'demo' or not configured():
        return False
    claimed_sig = fields.get('signature', '')
    if len(claimed_sig) != 32 or not hmac.compare_digest(
        claimed_sig.lower(), signature(pairs, os.environ['OG_PAYFAST_PASSPHRASE'])
    ):
        return False
    if fields.get('merchant_id') != os.environ['OG_PAYFAST_MERCHANT_ID']:
        return False
    if fields.get('m_payment_id') != order_id or fields.get('payment_status') != 'COMPLETE':
        return False
    if not fields.get('pf_payment_id'):
        return False
    try:
        if amount_string(fields.get('amount_gross')) != amount_string(expected_amount):
            return False
    except ValueError:
        return False
    # Payfast official docs require independent server confirmation.
    # Never accept a return_url redirect as evidence of payment.
    payload = params_string(pairs).encode('utf-8')
    request = Request(VALIDATE_URLS[current], data=payload, headers={'Content-Type': 'application/x-www-form-urlencoded'}, method='POST')
    try:
        with urlopen(request, timeout=12) as response:
            return response.status == 200 and response.read(100).strip() == b'VALID'
    except (OSError, TimeoutError):
        return False
