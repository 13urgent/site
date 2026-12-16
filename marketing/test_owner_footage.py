import unittest,tempfile,json
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import patch
import render_rotation as r
import schedule_owner_footage as s
class Footage(unittest.TestCase):
 def test_no_unapproved_service_or_unknown_selection(self):
  with tempfile.TemporaryDirectory()as d:
   self.assertIsNone(r.owner_footage({'service':'urgent'},Path(d)))
   with self.assertRaises(ValueError):r.owner_footage({'service':'chronoss','visual_footage':'owner-actions-20261216'},Path(d))
 def test_corrupted_cache_is_rejected(self):
  with tempfile.TemporaryDirectory()as d:
   root=Path(d);(root/'owner-actions-20261216.mp4').write_bytes(b'wrong')
   with patch.object(r,'OWNER_FOOTAGE',{**r.OWNER_FOOTAGE,'sha256':'0'*64}):
    with self.assertRaisesRegex(RuntimeError,'integrity'):r.owner_footage({'service':'urgent','visual_footage':'owner-actions-20261216'},root)
 def test_dates_are_existing_daily_slots_and_distinct(self):
  cfg=s.d.settings();topics=s.d.catalogue();posts=s.plans(topics,cfg)
  self.assertEqual(len({p['id']for p in posts}),4)
  self.assertEqual({p['service']for p in posts},{'linkedin','tiktok'})
  self.assertTrue(all('T09:00:00' in p['due_at']for p in posts))
  self.assertTrue(all(s.d.topic_for(day,0,topics,cfg).get('visual_footage')=='owner-actions-20261216'for day in s.DATES))
 def test_capacity_and_unknown_manual_posts_block(self):
  cfg=s.d.settings();posts=s.plans(s.d.catalogue(),cfg)
  with self.assertRaises(s.P.SafeFailure):s.validate_capacity([{'id':'manual','role':'founder','status':'scheduled'}],{'posts':{}},posts,cfg)
  rows=[{'id':str(i),'role':'founder','status':'scheduled'}for i in range(10)];state={'posts':{str(i):{'buffer_post_fingerprint':s.hashed(str(i))}for i in range(10)}}
  with self.assertRaises(s.P.SafeFailure):s.validate_capacity(rows,state,posts,cfg)
if __name__=='__main__':unittest.main()
