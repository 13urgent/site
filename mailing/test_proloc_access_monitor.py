import unittest
import proloc_access_monitor as m
class MonitorTests(unittest.TestCase):
 def test_no_claim_of_login_on_activation_only(self):
  p=m.payload({'activated':True,'first_login':None,'conditions_reviewed':False})
  self.assertIn('activation',p['request_id']);self.assertIn('pas encore enregistrée',p['body']);self.assertIn('reste à vérifier',p['body']);self.assertEqual(p['to'],'contact@13urgent.fr')
 def test_stable_content_for_dedup(self):
  a={'activated':True,'first_login':'2026-12-09T08:01:00+00:00','last_login':'2026-12-09T09:00:00','conditions_reviewed':False}
  b={**a,'last_login':'2026-12-09T10:00:00','conditions_reviewed':True}
  self.assertEqual(m.payload(a),m.payload(b));self.assertIn('first-login',m.payload(a)['request_id']);self.assertNotIn('mot de passe initial',m.payload(a)['body'])
if __name__=='__main__':unittest.main()
