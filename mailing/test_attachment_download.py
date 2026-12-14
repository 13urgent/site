import hashlib
import unittest
from unittest.mock import patch
import commercial_agent as agent


class Response:
    url = 'https://13urgent.fr/test.pdf'
    def __init__(self, raw): self.raw=raw
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def read(self, limit): return self.raw[:limit]


class AttachmentDownloadTests(unittest.TestCase):
    def test_temporary_html_response_is_retried_but_only_verified_pdf_is_returned(self):
        raw=b'%PDF-authorized-test'; digest=hashlib.sha256(raw).hexdigest()
        with patch.dict(agent.PDF_ATTACHMENTS, {'test':(Response.url,'test.pdf',digest)}), patch.object(agent,'urlopen',side_effect=[Response(b'<html>temporary error</html>'),Response(raw)]), patch.object(agent.time,'sleep'):
            self.assertEqual(agent.verified_pdf.__wrapped__('test'),(raw,'test.pdf',digest))

    def test_repeated_bad_digest_never_returns_a_pdf(self):
        with patch.dict(agent.PDF_ATTACHMENTS, {'test':(Response.url,'test.pdf','0'*64)}), patch.object(agent,'urlopen',side_effect=lambda *a,**k:Response(b'%PDF-corrupt')), patch.object(agent.time,'sleep'):
            with self.assertRaisesRegex(agent.CampaignError,'attachment_integrity_failed'):
                agent.verified_pdf.__wrapped__('test')
