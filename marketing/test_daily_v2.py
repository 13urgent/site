import copy,json,tempfile,unittest
from datetime import date,datetime,timezone
from pathlib import Path
from unittest.mock import patch
import daily_v2 as m
from cadence_v2_api import Client


class FakeClient:
    def __init__(self,rows,mode='ok'):
        self.rows=rows;self.edits=0;self.mode=mode
    def check_edit_schema(self):pass
    def scan(self):return list(self.rows.values())
    def post(self,pid):return self.rows[pid]
    def edit(self,pid,plan=None,draft=False):
        self.edits+=1
        if draft:
            if self.mode!='draft_fail':self.rows[pid]['status']='draft'
            return self.rows[pid]
        if self.mode in ('reject','draft_fail'):return {'rejected':True}
        if self.mode!='timeout_no_change':
            self.rows[pid].update(dueAt=plan['due_at'],schedulingType='automatic',assets=[{'source':plan['video_url']}],metadata={'isAiGenerated':True})
        if self.mode.startswith('timeout'):raise TimeoutError('uncertain')
        return self.rows[pid]


class Tests(unittest.TestCase):
    def setUp(self):
        self.config=m.settings();self.topics=m.catalogue()
    def test_two_posts_per_day_per_network_for_31_days(self):
        plan=m.horizon(date(2026,11,27),31,self.topics,self.config)
        self.assertEqual(len(plan),124);self.assertEqual(len({p['id'] for p in plan}),124)
        self.assertEqual({p['channel_name'] for p in plan},{'Haeckel Hamri','13urgentsite'})
        for offset in range(31):
            day=date(2026,11,27)+m.timedelta(days=offset)
            group=[p for p in plan if m.moment(p['due_at']).astimezone(m.PARIS).date()==day]
            self.assertEqual(len(group),4)
            for service,expected in [('linkedin',['10:00','17:00']),('tiktok',['10:00','19:00'])]:
                self.assertEqual([m.moment(p['due_at']).astimezone(m.PARIS).strftime('%H:%M') for p in group if p['service']==service],expected)
    def test_four_day_rolling_window_is_eight_posts_per_account(self):
        plan=m.horizon(date(2026,11,27),4,self.topics,self.config)
        self.assertEqual(sum(p['service']=='linkedin' for p in plan),8)
        self.assertEqual(sum(p['service']=='tiktok' for p in plan),8)
        self.assertTrue(all(p.get('video_url') for p in plan))
    def test_paris_clock_is_correct_in_summer_and_winter(self):
        winter=m.entry(date(2026,11,27),0,'linkedin',self.topics,self.config)
        summer=m.entry(date(2027,7,5),0,'linkedin',self.topics,self.config)
        self.assertTrue(winter['due_at'].endswith('09:00:00Z'));self.assertTrue(summer['due_at'].endswith('08:00:00Z'))
    def test_approved_old_texts_are_preserved_in_reserved_slots(self):
        for old,plan in m.migration_items(self.topics,self.config):self.assertEqual(plan['text'],old['text'])
    def test_old_moderation_hold_is_archived_and_company_page_removed(self):
        self.assertNotIn('tiktok',self.config['publication_holds'])
        self.assertTrue(self.config['publication_hold_history'])
        self.assertEqual(len(self.config['accounts']),2)
        self.assertTrue(self.config['enabled']);self.assertEqual(self.config['state_branch'],'marketing-state')

    def fixtures(self):
        state={'schema_version':1,'posts':{}};rows={}
        for index,(old,plan) in enumerate(m.migration_items(self.topics,self.config)):
            pid='private-'+str(index);h=m.hashed(pid)
            state['posts'][old['legacy_id']]={'status':'scheduled','buffer_post_fingerprint':h,'fingerprint':'old'}
            rows[pid]={'id':pid,'role':'founder' if plan['service']=='linkedin' else 'tiktok','status':'scheduled','dueAt':old['date']+'T11:15:00Z','text':plan['text'],'assets':[],'schedulingType':'automatic'}
        return state,rows

    def migration(self,mode):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);path=Path(temp.name)/'state.json';state,rows=self.fixtures();path.write_text(json.dumps(state));client=FakeClient(rows,mode)
        def persist(p,value):m.P.atomic_json(p,value)
        return path,client,patch.object(m,'persist',side_effect=persist)

    def test_migration_edits_same_ids_and_replay_does_not_edit_again(self):
        path,client,guard=self.migration('ok')
        with guard:
            report=m.migrate(client,path,self.topics,self.config)
            self.assertEqual(report['edited'],4);self.assertEqual(report['recreated'],0)
            self.assertEqual(client.edits,4)
            self.assertEqual(m.migrate(client,path,self.topics,self.config)['status'],'already_completed')
            self.assertEqual(client.edits,4)
        saved=json.loads(path.read_text());canonical=[r for k,r in saved['posts'].items() if k.startswith(m.PREFIX)]
        self.assertEqual(len(canonical),4)
        self.assertFalse(any('buffer_post_id' in r or 'channel_id' in r for r in saved['posts'].values()))
        self.assertEqual(len({r['buffer_post_fingerprint'] for r in canonical}),4)
    def test_uncertain_edit_readback_can_confirm_without_duplicate(self):
        path,client,guard=self.migration('timeout_changed')
        with guard:
            report=m.migrate(client,path,self.topics,self.config)
            self.assertEqual(report['edited'],4);self.assertEqual(client.edits,4)
    def test_uncertain_edit_not_applied_is_never_blindly_retried(self):
        path,client,guard=self.migration('timeout_no_change')
        with guard:
            with self.assertRaises(m.P.SafeFailure):m.migrate(client,path,self.topics,self.config)
            with self.assertRaises(m.P.SafeFailure):m.migrate(client,path,self.topics,self.config)
        self.assertEqual(client.edits,1)
    def test_failed_cancellation_cannot_create_replacement(self):
        path,client,guard=self.migration('draft_fail')
        with guard,patch.object(m.P,'run') as create:
            with self.assertRaisesRegex(m.P.SafeFailure,'daily2_old_cancellation_not_confirmed'):m.migrate(client,path,self.topics,self.config)
            create.assert_not_called()
    def test_unknown_company_post_is_not_silently_deleted(self):
        path,client,guard=self.migration('ok');client.rows['unknown']={'id':'unknown','role':'company','status':'scheduled','dueAt':'2026-11-29T10:00:00Z'}
        with guard:
            with self.assertRaisesRegex(m.P.SafeFailure,'unknown_company_page_post_requires_review'):m.migrate(client,path,self.topics,self.config)
        self.assertEqual(client.edits,0)

    def test_pending_statuses_are_requested_separately(self):
        client=Client('local-test-only');queries=[]
        def query(text):
            queries.append(text)
            return {'posts':{'edges':[],'pageInfo':{'hasNextPage':False,'endCursor':None}}}
        contexts={'founder':{'organization':'private-org','id':'private-channel'}}
        with patch.object(client,'all_channels',return_value=contexts),patch.object(client,'query',side_effect=query):
            self.assertEqual(client.scan(),[])
        self.assertEqual(len(queries),6)
        self.assertTrue(all('status:['+status+']' in query for status,query in zip(('scheduled','sending','needs_approval','sent','error','draft'),queries)))

    def test_pending_history_is_never_silently_truncated(self):
        client=Client('local-test-only');calls=[]
        def query(text):
            calls.append(text)
            return {'posts':{'edges':[],'pageInfo':{'hasNextPage':True,'endCursor':'cursor-'+str(len(calls))}}}
        contexts={'founder':{'organization':'private-org','id':'private-channel'}}
        with patch.object(client,'all_channels',return_value=contexts),patch.object(client,'query',side_effect=query):
            with self.assertRaisesRegex(m.P.SafeFailure,'cadence_pending_scan_incomplete'):client.scan()
        self.assertEqual(len(calls),5)


class MazikGateTests(unittest.TestCase):
    def setUp(self):
        import mazik_audio as ma
        self.ma=ma;self.cfg=m.settings();self.manifest=ma.load(self.cfg);self.topics=m.catalogue()

    def topic(self,day,slot):return m.topic_for(day,slot,self.topics,self.cfg)

    def test_selects_approved_track_by_date_slot_and_french_voice(self):
        day=date(2026,12,28)
        a=self.ma.spec_for(self.manifest,day,0,self.topic(day,0))
        b=self.ma.spec_for(self.manifest,day,1,self.topic(day,1))
        self.assertEqual(a['track_id'],'man-hide-40');self.assertEqual(a['track']['excerpt_start_seconds'],40)
        self.assertEqual(a['voice']['language'],'fr')
        self.assertEqual(b['preseed']['sha256'],'753119e16e56a94dcd13bd22c0d8a33dc6fd43a20567217baf1eb229b8187685')
        self.assertTrue(b['voice']['clean_voice_verified'])
        old=copy.deepcopy(self.manifest)
        old['rotation']=['man-hide-40','alternate-approved']
        old['tracks']['alternate-approved']={**old['tracks']['man-hide-40'],'title':'Synthetic manifest fixture'}
        # The approved preseed is pinned to the original track, and can never be silently swapped.
        with self.assertRaisesRegex(self.ma.AudioError,'preseed_not_approved'):
            self.ma.spec_for(old,day,1,self.topic(day,1))
        day=date(2026,12,29)
        self.assertEqual(self.ma.spec_for(old,day,1,self.topic(day,1))['track_id'],'alternate-approved')

    def test_rejects_old_music_new_creation_and_unverified_voices(self):
        old=date(2026,12,27)
        with self.assertRaisesRegex(self.ma.AudioError,'before_cutover'):
            self.ma.spec_for(self.manifest,old,0,self.topic(old,0))
        day=date(2026,12,28);topic=self.topic(day,0)
        data=copy.deepcopy(self.manifest);data['narration'][topic['service']]['clean_voice_verified']=False
        with self.assertRaisesRegex(self.ma.AudioError,'clean_french_narration_required'):
            self.ma.spec_for(data,day,0,topic)
        data=copy.deepcopy(self.manifest);data['tracks']['man-hide-40']['artist']='Other'
        with self.assertRaisesRegex(self.ma.AudioError,'track_not_authorized'):
            self.ma.spec_for(data,day,0,topic)
        with self.assertRaisesRegex(self.ma.AudioError,'manifest_required'):self.ma.load({'daily_v2':{}})

    def test_legacy_urls_and_pending_fingerprints_are_not_changed(self):
        old=date(2026,12,27);topic=self.topic(old,0)
        plan=m.entry(old,0,'linkedin',self.topics,self.cfg)
        self.assertEqual(plan['video_url'],'https://raw.githubusercontent.com/13urgent/site/gh-pages/videos/daily2/2026-12-27/voice-music-v2-20261126-'+topic['id']+'-s0.mp4')
        with self.assertRaisesRegex(m.P.SafeFailure,'old_slot_requires_review'):
            m.legacy_queue_guard([plan],{'posts':{}},self.manifest)
        state={'posts':{plan['id']:{'status':'scheduled','fingerprint':m.fingerprint(plan)}}}
        before=json.dumps(state,sort_keys=True)
        m.legacy_queue_guard([plan],state,self.manifest)
        self.assertEqual(json.dumps(state,sort_keys=True),before)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(m.P.SafeFailure,'old_media_missing'):
                m.approved_mazik_guard(old,0,topic,self.cfg,Path(tmp),self.manifest)
            _,p=m.media_target(old,0,topic,self.cfg,Path(tmp));p.parent.mkdir(parents=True)
            p.write_bytes(b'old immutable media')
            _,checked,create=m.approved_mazik_guard(old,0,topic,self.cfg,Path(tmp),self.manifest)
            self.assertFalse(create);self.assertEqual(checked.read_bytes(),b'old immutable media')

    def test_missing_corrupt_or_unowned_assets_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'original-background.wav').write_bytes(b'old fallback')
            day=date(2026,12,28);plan=self.ma.spec_for(self.manifest,day,0,self.topic(day,0))
            with self.assertRaisesRegex(self.ma.AudioError,'asset_integrity_failed'):
                self.ma.verified_inputs(root,plan)
            wrong={**plan['track'],'path':'videos/mazik/../wrong.mp4'}
            with self.assertRaisesRegex(self.ma.AudioError,'path_invalid'):
                self.ma.local_asset(root,wrong)
            p=root/plan['track']['path'];p.parent.mkdir(parents=True);p.write_bytes(b'wrong')
            with self.assertRaisesRegex(self.ma.AudioError,'asset_integrity_failed'):
                self.ma.local_asset(root,plan['track'])

    def test_preseed_is_exactly_immutable_or_missing_blocks(self):
        day=date(2026,12,28);topic=self.topic(day,1);plan=self.ma.spec_for(self.manifest,day,1,topic)
        with tempfile.TemporaryDirectory() as tmp,patch.object(self.ma,'verified_inputs'):
            root=Path(tmp)
            with self.assertRaisesRegex(m.P.SafeFailure,'approved_preseed_missing'):
                m.approved_mazik_guard(day,1,topic,self.cfg,root,self.manifest)
            _,target=m.media_target(day,1,topic,self.cfg,root);target.parent.mkdir(parents=True);target.write_bytes(b'bad preseed')
            with self.assertRaisesRegex(self.ma.AudioError,'existing_media_proof_missing'):
                m.approved_mazik_guard(day,1,topic,self.cfg,root,self.manifest)
            with patch.object(self.ma,'verify_existing',side_effect=self.ma.AudioError('mazik_preseed_hash_mismatch')):
                with self.assertRaisesRegex(self.ma.AudioError,'preseed_hash_mismatch'):
                    m.approved_mazik_guard(day,1,topic,self.cfg,root,self.manifest)
            self.assertEqual(target.read_bytes(),b'bad preseed')

    def test_mix_math_keeps_speech_above_approved_bed_and_requires_silence(self):
        import array
        duration=5;n=self.ma.SAMPLE_RATE*duration
        # Pure numeric fixture, not speech or music generation. Mock all media decoding.
        voice=array.array('f',(0.22 if i%2 else -.22 for i in range(2*n)))
        for start,end in ((0,48000),(2*48000,3*48000),(4*48000,5*48000)):
            voice[start*2:end*2]=array.array('f',[0.]*(2*(end-start)))
        music=array.array('f',(.1 if (i//7)%2 else -.1 for i in range(2*n)))
        with tempfile.TemporaryDirectory() as tmp,patch.object(self.ma,'decode',side_effect=[voice,music]):
            p=Path(tmp)/'test-numerical-fixture.wav'
            result=self.ma.mix_existing(None,None,duration,40,p)
            self.assertGreaterEqual(result['speech_active_rms_db']-result['music_under_speech_rms_db'],8)
            self.assertGreaterEqual(result['active_voice_mix_correlation'],.90)
            self.assertTrue(result['source_audio_only_verified'])
        with tempfile.TemporaryDirectory() as tmp,patch.object(self.ma,'decode',side_effect=[music,music]):
            with self.assertRaisesRegex(self.ma.AudioError,'clean_voice_silence_not_verified'):
                self.ma.mix_existing(None,None,duration,40,Path(tmp)/'out.wav')

    def test_speech_gate_does_not_penalize_music_in_narration_gaps(self):
        import array,render_rotation as rr
        # Numeric decimated-signal fixture: active samples match perfectly, only quiet gaps differ.
        original=array.array('f',(.22 if i%2 else -.22 for i in range(8000)))
        original.extend([0.]*24000)
        mixed=array.array('f',original[:8000]);mixed.extend([.2]*24000)
        with patch.object(rr.subprocess,'check_output',side_effect=[original.tobytes(),mixed.tobytes()]):
            whole=rr.voice_correlation(None,None)
        with patch.object(rr.subprocess,'check_output',side_effect=[original.tobytes(),mixed.tobytes()]):
            active=rr.voice_correlation(None,None,active_only=True)
        self.assertLess(whole,.65);self.assertGreater(active,.95)

    def test_renderer_rejects_missing_mazik_manifest_before_media_access(self):
        import render_rotation as rr
        with tempfile.TemporaryDirectory() as tmp,patch.object(rr,'source_for',side_effect=AssertionError('legacy source accessed')),patch.object(rr,'fetch',side_effect=AssertionError('legacy fetch invoked')):
            with self.assertRaisesRegex(self.ma.AudioError,'manifest_and_local_media_required'):
                rr.render(self.topic(date(2026,12,28),0),date(2026,12,28),0,Path(tmp))


    def test_new_rotation_preserves_history_and_cycles_eligible_titles(self):
        from datetime import timedelta
        effective=date.fromisoformat(self.manifest['rotation_effective_from'])
        self.assertEqual(self.manifest['rotation'],['man-hide-40'])
        for day in (date(2026,12,28),date(2026,12,31),date(2027,1,1),effective-timedelta(days=1)):
            for slot in (0,1):
                self.assertEqual(self.ma.spec_for(self.manifest,day,slot,self.topic(day,slot))['track_id'],'man-hide-40')
        keys=[]
        for i in range(16):
            day=effective+timedelta(days=i//2);slot=i%2
            plan=self.ma.spec_for(self.manifest,day,slot,self.topic(day,slot))
            keys.append(plan['track_id'])
            self.assertNotIn('After the Headlights',plan['track']['title'])
            if plan['track_id']=='man-hide-40':
                self.assertIsNone(plan['premix'])
            else:
                self.assertEqual(plan['premix']['voice_source_sha256'],plan['voice']['sha256'])
                self.assertTrue(plan['premix']['path'].startswith('videos/mazik-ad-mixes/'))
                self.assertEqual(set(plan['track']['service_mixes']),set(self.ma.NARRATION_PATHS))
                self.assertNotIn('path',plan['track'])
        self.assertEqual(len(set(keys[:8])),8)
        self.assertEqual(keys[:8],keys[8:])

    def test_premixes_reject_tampering_or_missing_sources(self):
        data=copy.deepcopy(self.manifest)
        day=date.fromisoformat(data['rotation_effective_from']);topic=self.topic(day,0)
        plan=self.ma.spec_for(data,day,0,topic);key=plan['track_id'];service=plan['service']
        self.assertIsNotNone(plan['premix'])
        variants=[('voice_source_sha256','1'*64,'mix_voice_identity_invalid'),
                  ('source_voice_correlation',.5,'mix_proof_invalid'),
                  ('path','videos/mazik/standalone.mp4','mix_path_invalid')]
        for field,value,error in variants:
            modified=copy.deepcopy(data);modified['tracks'][key]['service_mixes'][service][field]=value
            with self.assertRaisesRegex(self.ma.AudioError,error):
                self.ma.spec_for(modified,day,0,topic)
        modified=copy.deepcopy(data);modified['tracks'][key]['service_mixes'].pop(service)
        with self.assertRaisesRegex(self.ma.AudioError,'mix_service_mapping_invalid'):
            self.ma.spec_for(modified,day,0,topic)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(self.ma.AudioError,'asset_integrity_failed'):
                self.ma.verified_inputs(tmp,plan)


if __name__=='__main__':unittest.main()
