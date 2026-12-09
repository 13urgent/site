"""Send only issued and operator-approved F27 PROLOC invoices; never create prices."""
import base64,hashlib,json,os,re,smtplib,ssl,time,urllib.request
from email.message import EmailMessage
from email import policy
from email.utils import parseaddr,format_datetime
from datetime import datetime,timezone
from cryptography.hazmat.primitives.serialization import load_ssh_private_key
import commercial_agent
BASE='https://f27-proloc.13urgent.fr'

def call(path,body):
 raw=json.dumps(body,separators=(',',':')).encode();stamp=int(time.time());key=load_ssh_private_key(os.environ['CHRONOSS_MAINTENANCE_SSH_KEY'].replace('\r\n','\n').strip().encode(),password=None)
 message=('f27-proloc:billing:POST:'+path+':'+str(stamp)+':'+hashlib.sha256(raw).hexdigest()).encode();signature=base64.b64encode(key.sign(message)).decode()
 req=urllib.request.Request(BASE+path,data=raw,headers={'Content-Type':'application/json','X-Proloc-At':str(stamp),'X-Proloc-Signature':signature})
 with urllib.request.urlopen(req,timeout=30)as r:return json.load(r)

def make_message(job):
 for name in ['to','reply_to']:
  value=job[name]
  if not isinstance(value,str)or parseaddr(value)[1]!=value or '@'not in value or any(c in value for c in '\r\n,;<> '):raise ValueError('invalid_delivery_address')
 if not re.fullmatch('[a-f0-9]{32}',job['id']):raise ValueError('invalid_invoice_reference')
 raw=base64.b64decode(job['pdf_base64'],validate=True)
 if not raw.startswith(b'%PDF')or len(raw)>10000000 or hashlib.sha256(raw).hexdigest()!=job['pdf_sha256']:raise ValueError('invoice_integrity_failed')
 m=EmailMessage(policy=policy.SMTP);m['From']='F27 PROLOC <contact@13urgent.fr>';m['To']=job['to'];m['Reply-To']=job['reply_to'];m['Subject']=job['subject'];m['Date']=format_datetime(datetime.now(timezone.utc));m['Message-ID']='<f27-invoice-'+job['id']+'-'+job['pdf_sha256'][:12]+'@13urgent.fr>';m.set_content(job['body']);m.add_attachment(raw,maintype='application',subtype='pdf',filename=job['number']+'.pdf');return m

def deliver_one(job,smtp,archive,report=call):
 started=False
 try:
  message=make_message(job)
  if archive.contains(message['Message-ID']):report('/api/billing/service/result/'+job['id'],{'token':job['token'],'state':'sent'});return {'accepted':0,'reconciled':1}
  started=True;refused=smtp.send_message(message,from_addr='contact@13urgent.fr',to_addrs=[job['to']])
  if refused:report('/api/billing/service/result/'+job['id'],{'token':job['token'],'state':'rejected'});return {'accepted':0,'rejected':1}
  archived=True
  try:archive.append(message)
  except Exception:archived=False
  report('/api/billing/service/result/'+job['id'],{'token':job['token'],'state':'sent'});return {'accepted':1,'archived':int(archived)}
 except Exception:
  try:report('/api/billing/service/result/'+job['id'],{'token':job['token'],'state':'uncertain'if started else'rejected'})
  except Exception:pass
  return {'accepted':0,'needs_review':1}

def main():
 state=call('/api/billing/service/state',{})
 if not state['enabled']or not state['pending']:print(json.dumps({'status':'billing_disabled_or_no_approved_invoice','emails_sent':0}));return
 password=os.environ.get('CONTACT_MAIL_PASSWORD','')
 if not password:raise ValueError('mail_configuration_missing')
 smtp=smtplib.SMTP_SSL('ssl0.ovh.net',465,timeout=30,context=ssl.create_default_context());smtp.login('contact@13urgent.fr',password);archive=commercial_agent.SentArchive(password);results=[]
 try:
  for _ in range(10):
   job=call('/api/billing/service/next',{})['job']
   if not job:break
   results.append(deliver_one(job,smtp,archive))
  print(json.dumps({'status':'approved_invoices_processed','accepted_by_mail_server':sum(r.get('accepted',0)for r in results),'needs_review':sum(r.get('needs_review',0)for r in results)}))
 finally:
  archive.close()
  try:smtp.quit()
  except Exception:pass
if __name__=='__main__':
 try:main()
 except Exception as error:print(json.dumps({'status':'invoice_service_failed','error_type':type(error).__name__}));raise SystemExit(1)
