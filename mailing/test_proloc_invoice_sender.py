import base64,hashlib,unittest
from types import SimpleNamespace
import proloc_invoice_sender as m
class SenderTests(unittest.TestCase):
 def job(self):
  raw=b'%PDF-1.4 FAKE TEST ONLY';return {'id':'a'*32,'number':'TEST-ONLY-1','token':'FAKE','to':'customer@example.invalid','reply_to':'lessor@example.invalid','subject':'TEST FICTIF','body':'AUCUN ENVOI REEL','pdf_base64':base64.b64encode(raw).decode(),'pdf_sha256':hashlib.sha256(raw).hexdigest()}
 def run_job(self,send=None,exists=False,append=None,job=None):
  from unittest.mock import Mock
  smtp=Mock();smtp.send_message.side_effect=send if isinstance(send,Exception)else None;smtp.send_message.return_value={}if send is None else send
  archive=Mock();archive.contains.return_value=exists
  if append:archive.append.side_effect=append
  reports=[];r=m.deliver_one(job or self.job(),smtp,archive,lambda p,b:reports.append(b));return r,smtp,reports
 def test_acceptance_recorded_without_exposing_customer_data(self):
  r,smtp,reports=self.run_job();self.assertEqual(r['accepted'],1);self.assertEqual(reports[-1]['state'],'sent');self.assertNotIn('@',str(r))
 def test_uncertain_smtp_is_not_assumed_sent(self):
  r,smtp,reports=self.run_job(send=TimeoutError());self.assertEqual(r['accepted'],0);self.assertEqual(reports[-1]['state'],'uncertain')
 def test_archived_message_reconciles_without_resend(self):
  r,smtp,reports=self.run_job(exists=True);smtp.send_message.assert_not_called();self.assertEqual(reports[-1]['state'],'sent');self.assertEqual(r['accepted'],0)
 def test_integrity_or_header_error_cannot_send(self):
  for change in ({'pdf_sha256':'0'*64},{'to':'customer@example.invalid\nBcc: other@example.invalid'}):
   r,smtp,reports=self.run_job(job={**self.job(),**change});smtp.send_message.assert_not_called();self.assertEqual(reports[-1]['state'],'rejected')
 def test_sent_archive_failure_does_not_send_twice_or_mark_not_sent(self):
  r,smtp,reports=self.run_job(append=RuntimeError('test'));self.assertEqual(smtp.send_message.call_count,1);self.assertEqual(r['accepted'],1);self.assertEqual(reports[-1]['state'],'sent')
if __name__=='__main__':unittest.main()
