import unittest
from datetime import datetime,timezone,timedelta
from snooker_strategy import prematch,new_signal,live_update,settle,stats
from snooker_report import prepare

NOW=datetime(2026,12,4,15,0,tzinfo=timezone.utc)
def dt(delta=0): return (NOW+timedelta(seconds=delta)).isoformat()

def row(play,score='0-1'):
    return dict(id='123',home=' Alice  ',away='Bob',in_play=play,stale=False,score=score,kickoff_utc=dt(-3600 if play else 3600),polled_at=dt())

def q(side,odds):
    return dict(group_name='Match Winner',line='To Win',side=side,odds_dec=odds,ts=dt(-120),suspended=False)

class SnookerTests(unittest.TestCase):
    def setUp(self):
        self.pre=row(False)
        self.pre['quotes']=[q('Alice',1.50),q('Bob',2.30)]
        self.pre_record=prematch(self.pre,NOW)
        self.assertIsNotNone(self.pre_record)
        self.pre_record['kickoff']=dt(-3600)
        self.live=row(True)
        self.sig=new_signal(self.live,self.pre_record,NOW)
        self.assertIsNotNone(self.sig)
    def test_prematch_favorite(self): self.assertEqual(self.pre_record['favorite'],0)
    def test_no_unknown_market(self):
        self.pre['quotes'][0]['group_name']='Total Frames'
        self.assertIsNone(prematch(self.pre,NOW))
    def test_conflicting_quote(self):
        self.pre['quotes'].append(q('Alice',1.55))
        self.assertIsNone(prematch(self.pre,NOW))
    def test_strict_initial_score(self):
        self.assertIsNone(new_signal(row(True,'0-2'),self.pre_record,NOW))
    def test_first_frame_recovery(self):
        self.assertTrue(live_update(self.sig,row(True,'1-1'),NOW))
        self.assertTrue(self.sig['s1'])
    def test_first_frame_failure(self):
        self.assertTrue(live_update(self.sig,row(True,'0-2'),NOW))
        self.assertFalse(self.sig['s1'])
    def test_skipped_unknown(self):
        self.assertTrue(live_update(self.sig,row(True,'1-2'),NOW))
        self.assertTrue(self.sig['s1_closed'])
        self.assertIsNone(self.sig['s1'])
    def test_final_verified(self):
        r=dict(fixture_id='123',home='Alice',away='Bob',status='finished',final_score='4-3',finished_at=dt(7200))
        self.assertTrue(settle(self.sig,r,NOW+timedelta(seconds=7300)))
        self.assertTrue(self.sig['s2'])
        self.assertTrue(self.sig['s1_closed'])
        self.assertIsNone(self.sig['s1'])
    def test_unknown_not_settled(self):
        r=dict(fixture_id='123',home='Alice',away='Bob',status='unknown',final_score='4-3',finished_at=dt(7200))
        self.assertFalse(settle(self.sig,r,NOW+timedelta(seconds=7300)))
    def test_stale_live(self):
        self.live['polled_at']=dt(-200)
        self.assertIsNone(new_signal(self.live,self.pre_record,NOW))
    def test_report_only_confirmed(self):
        state={'signals':{'123':self.sig}}
        self.sig['telegram']={'chat_id':'-123','message_id':15}
        report=prepare(state,NOW+timedelta(days=1),'daily','-123')
        self.assertIn('Alert pubblicati: 1',report)
        self.assertIn('S1',report)
        self.assertIn('S2',report)
        self.assertIn('Alert pubblicati: 0',prepare(state,NOW+timedelta(days=1),'daily','-999'))
    def test_stats(self): self.assertEqual(stats({'123':self.sig})['S1']['pending'],1)
if __name__=='__main__': unittest.main()
