"""Read-only dedicated-document relay; never sends or changes mailbox messages."""
import base64,email,hashlib,imaplib,json,os,ssl,time,urllib.request,urllib.error
from email import policy
from email.utils import getaddresses
from cryptography.hazmat.primitives import serialization
BASE='https://f27-proloc.13urgent.fr'
EXTENSIONS=('.pdf','.jpg','.jpeg','.png','.heic','.heif','.webp')
MAX_FILE=6*1024*1024

def call(path,value=None,raw=None,filename=''):
 raw=raw if raw is not None else json.dumps(value or{},separators=(',',':')).encode()
 at=str(int(time.time()));encoded=base64.b64encode(filename.encode()).decode()if filename else''
 private=serialization.load_ssh_private_key(os.environ['CHRONOSS_MAINTENANCE_SSH_KEY'].encode(),password=None)
 message=('f27-proloc:accounting:POST:'+path+':'+at+':'+hashlib.sha256(raw).hexdigest()+':'+encoded).encode()
 headers={'Content-Type':'application/octet-stream'if filename else'application/json','X-Proloc-At':at,'X-Proloc-Filename':encoded,'X-Proloc-Signature':base64.b64encode(private.sign(message)).decode()}
 request=urllib.request.Request(BASE+path,data=raw,headers=headers,method='POST')
 with urllib.request.urlopen(request,timeout=40)as response:return json.load(response)

def eligible(message,source):
 fields=['From','To','Cc','Delivered-To','X-Original-To','Resent-To','Resent-From']
 addresses={address.lower()for _,address in getaddresses([str(value)for field in fields for value in message.get_all(field,[])])}
 return source.lower()in addresses

def attachments(message):
 for part in message.walk():
  if part.is_multipart():continue
  filename=part.get_filename()
  if not filename or not filename.lower().endswith(EXTENSIONS):continue
  raw=part.get_payload(decode=True)
  if not raw or len(raw)>MAX_FILE:yield filename,None
  else:yield filename,raw

def fetch_bytes(response):
 return b''.join(item[1]for item in response if isinstance(item,tuple)and isinstance(item[1],bytes))

def process(mail,config,invoke=call):
 counts={'messages_examined':0,'eligible_messages':0,'imported':0,'duplicates':0,'needs_review':0,'ignored':0}
 typ,_=mail.select('INBOX',readonly=True)
 if typ!='OK':raise ValueError('inbox_unavailable')
 validity=str(mail.response('UIDVALIDITY')[1][0].decode())
 typ,data=mail.uid('search',None,'ALL')
 if typ!='OK':raise ValueError('search_unavailable')
 ids=[v.decode()for v in data[0].split()][-500:][::-1]if data and data[0]else[]
 seen=set(invoke('/api/accounting/service/seen',{'validity':validity,'ids':ids})['seen'])if ids else set()
 completed=[]
 for uid in ids:
  if uid in seen:continue
  if counts['messages_examined']>=50:break
  counts['messages_examined']+=1
  typ,data=mail.uid('fetch',uid,'(BODY.PEEK[HEADER.FIELDS (FROM TO CC DELIVERED-TO X-ORIGINAL-TO RESENT-TO RESENT-FROM)])')
  if typ!='OK':counts['needs_review']+=1;continue
  header=email.message_from_bytes(fetch_bytes(data),policy=policy.default)
  if not eligible(header,config['source_address']):counts['ignored']+=1;completed.append(uid);continue
  counts['eligible_messages']+=1
  typ,size_data=mail.uid('fetch',uid,'(RFC822.SIZE)')
  import re
  size=re.search(rb'RFC822.SIZE\s+(\d+)',b' '.join(x for x in size_data if isinstance(x,bytes)))if typ=='OK'else None
  if not size or int(size.group(1))>32*1024*1024:counts['needs_review']+=1;continue
  typ,data=mail.uid('fetch',uid,'(BODY.PEEK[])')
  if typ!='OK':counts['needs_review']+=1;continue
  message=email.message_from_bytes(fetch_bytes(data),policy=policy.default);ok=True;number=0
  for filename,raw in attachments(message):
   number+=1
   if number>100:counts['needs_review']+=1;ok=False;break
   if raw is None:counts['needs_review']+=1;ok=False;continue
   try:
    result=invoke('/api/accounting/service/import',raw=raw,filename=filename)
    counts['duplicates'if result['duplicate']else'imported']+=1
   except Exception:counts['needs_review']+=1;ok=False
  if ok:completed.append(uid)
 if completed:invoke('/api/accounting/service/complete',{'validity':validity,'ids':completed})
 return counts

def main():
 state=call('/api/accounting/service/state')
 if not state['enabled']:print(json.dumps({'status':'relay_suspended'}));return
 if state['imap_host']!='ssl0.ovh.net':raise ValueError('unexpected_mail_host')
 password=os.environ.get('CONTACT_MAIL_PASSWORD','')
 if not password:raise ValueError('mail_configuration_missing')
 mail=None
 try:
  mail=imaplib.IMAP4_SSL(state['imap_host'],993,ssl_context=ssl.create_default_context(),timeout=30)
  mail.login(state['imap_user'],password);result=process(mail,state)
  call('/api/accounting/service/result',{'error':bool(result['needs_review'])});print(json.dumps({'status':'relay_checked',**result}))
 except Exception:
  try:call('/api/accounting/service/result',{'error':True})
  except Exception:pass
  raise
 finally:
  if mail:
   try:mail.logout()
   except Exception:pass
if __name__=='__main__':
 try:main()
 except Exception as error:print(json.dumps({'status':'relay_failed','error_type':type(error).__name__}));raise SystemExit(1)
