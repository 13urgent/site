import sys,unittest,email
from pathlib import Path
from email.message import EmailMessage
sys.path.insert(0,str(Path(__file__).parent))
import proloc_accounting_relay as r
class Relay(unittest.TestCase):
 def test_scope_and_attachments_including_inline_photos(self):
  m=EmailMessage();m['To']='Admin <admin-documents@example.invalid>';m['From']='farouk@example.invalid';m.set_content('FICTIF');m.add_attachment(b'PDF FICTIF',maintype='application',subtype='pdf',filename='facture.pdf');m.add_attachment(b'PHOTO FICTIVE',maintype='image',subtype='png',filename='ticket.png',disposition='inline');m.add_attachment(b'IGNORER',maintype='application',subtype='octet-stream',filename='x.exe')
  self.assertTrue(r.eligible(m,'admin-documents@example.invalid'));self.assertEqual(len(list(r.attachments(m))),2)
  m.replace_header('To','contact@example.invalid');self.assertFalse(r.eligible(m,'admin-documents@example.invalid'))
  m.replace_header('From','admin-documents@example.invalid');self.assertTrue(r.eligible(m,'admin-documents@example.invalid'))
 def test_readonly_and_preserving_seen_state(self):
  message=EmailMessage();message['To']='admin-documents@example.invalid';message['From']='test@example.invalid';message.set_content('FICTIF');message.add_attachment(b'PDF FICTIF',maintype='application',subtype='pdf',filename='facture.pdf');body=message.as_bytes();calls=[];imap_calls=[]
  class Mail:
   def select(self,name,readonly=False):self.readonly=readonly;assert readonly;return 'OK',[]
   def response(self,name):return name,[b'12']
   def uid(self,verb,*args):
    imap_calls.append((verb,args))
    if verb=='search':return 'OK',[b'1 2']
    if args[1]=='(RFC822.SIZE)':return 'OK',[b'2 (RFC822.SIZE '+str(len(body)).encode()+b')']
    if 'HEADER.FIELDS'in args[1]:return 'OK',[(b'HEADER',b'To: admin-documents@example.invalid\r\n')]
    return 'OK',[(b'DATA',body)]
  def call(path,b=None,**kwargs):
   calls.append((path,b,kwargs))
   if path.endswith('/seen'):return {'seen':['1']}
   if path.endswith('/import'):return {'duplicate':False}
   return {}
  result=r.process(Mail(),{'source_address':'admin-documents@example.invalid'},call)
  self.assertEqual(result['imported'],1);self.assertEqual(result['messages_examined'],1)
  self.assertFalse(any(x[0].lower()in ['store','copy','expunge']for x in imap_calls));self.assertTrue(any('BODY.PEEK[]'in str(x)for x in imap_calls))
  self.assertEqual(calls[-1][1]['ids'],['2'])
  calls.clear()
  def failed(path,b=None,**kwargs):
   calls.append((path,b,kwargs))
   if path.endswith('/seen'):return {'seen':['1']}
   if path.endswith('/import'):raise OSError('TEST ambiguous import')
   return {}
  result=r.process(Mail(),{'source_address':'admin-documents@example.invalid'},failed)
  self.assertEqual(result['needs_review'],1);self.assertFalse(any(path.endswith('/complete')for path,_,_ in calls))

if __name__=='__main__':unittest.main()
