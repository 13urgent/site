from email.message import EmailMessage
import unittest
import retrieve_transport_attachment as reader


class EnquiryTests(unittest.TestCase):
    def test_only_pizza_galway_matches(self):
        m = EmailMessage(); m['Subject'] = 'Transport four à pizza'; m.set_content('Livraison GALWAY H91 ANH9')
        self.assertTrue(reader.matches(m))
        m.set_content('Paris'); self.assertFalse(reader.matches(m))
        m.replace_header('Subject', 'Confidentiel'); m.set_content('Galway'); self.assertFalse(reader.matches(m))

    def test_attachment_names_are_generated_and_executables_excluded(self):
        m = EmailMessage(); m.set_content('pizza Galway')
        m.add_attachment(b'%PDF-test', maintype='application', subtype='pdf', filename='../../secret.pdf')
        m.add_attachment(b'bad', maintype='application', subtype='octet-stream', filename='program.exe')
        metadata, files = reader.collect(m, '123')
        self.assertEqual([x[0] for x in files], ['123-attachment-1.pdf'])
        self.assertEqual(metadata['attachments'][0]['original_name'], '../../secret.pdf')
