"""Local email queue; no messages leave the machine unless SMTP is configured."""
import os, sqlite3, smtplib, ssl, sys, time
import auth_config
from email.message import EmailMessage
from pathlib import Path
DB=Path(__file__).with_name('store.sqlite3')
def enqueue(c,address,subject,body):
    if address:
        c.execute('INSERT INTO mail_queue(address,subject,body) VALUES (?,?,?)',(address,subject,body))
def run():
    with sqlite3.connect(DB) as c:
        rows=c.execute('SELECT id,address,subject,body FROM mail_queue WHERE sent=0 ORDER BY id').fetchall()
        if '--preview' in sys.argv:
            for i,a,s,b in rows: print(f'#{i} {a}\n{s}\n{b}\n')
            return
        host=os.environ.get('OG_SMTP_HOST'); sender=os.environ.get('OG_SMTP_FROM'); user=os.environ.get('OG_SMTP_USER'); password=os.environ.get('OG_SMTP_PASSWORD')
        if not host or not sender: raise SystemExit('SMTP disabled. Use python mail_tools.py --preview to inspect local test messages.')
        with smtplib.SMTP(host,int(os.environ.get('OG_SMTP_PORT','587')),timeout=20) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if user: smtp.login(user,password or '')
            for i,a,s,b in rows:
                msg=EmailMessage(); msg['From']=sender; msg['To']=a; msg['Subject']=s; msg.set_content(b)
                smtp.send_message(msg); c.execute('UPDATE mail_queue SET sent=1 WHERE id=?',(i,)); c.commit()
        print(f'Sent {len(rows)} queued messages.')
if __name__=='__main__':
    if '--watch' in sys.argv:
        if not os.environ.get('OG_SMTP_HOST') or not os.environ.get('OG_SMTP_FROM'):raise SystemExit('Configure SMTP first.')
        while True:
            try:run()
            except (OSError,smtplib.SMTPException,sqlite3.Error):print('Mail delivery failed; retrying in 30 seconds.',flush=True)
            time.sleep(30)
    else:run()
