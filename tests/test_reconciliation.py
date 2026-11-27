import unittest
from copy import deepcopy
from decimal import Decimal as D
from reconcile import reconcile, load, ROOT

class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.n=[dict(session_id='S1',imsi='001010000000001',partner_id='P',start_utc='2026-10-01T00:00:00Z',duration_s=10,bytes_total=1048576)]
        self.m=deepcopy(self.n)
        self.r=[dict(session_id='S1',partner_id='P',rated_volume_mb='1',rate='1',amount='1',currency='USD')]
        self.d=[dict(partner_id='P',day='2026-10-01',record_count=1,charge_total_usd='1')]
        self.t={'P':dict(rate_per_mb='1',currency='USD'),'Q':dict(rate_per_mb='2',currency='USD')}
    def check(self, cat, impact=None):
        issues, daily=reconcile(self.n,self.m,self.r,self.d,self.t)
        hits=[x for x in issues if x['category']==cat]
        self.assertTrue(hits,cat)
        if impact is not None: self.assertIn(D(impact),[x['impact_usd'] for x in hits])
        return issues,daily
    def test_clean(self): self.assertEqual(reconcile(self.n,self.m,self.r,self.d,self.t)[0],[])
    def test_dropped(self):
        self.m=[]; self.r=[]; self.d[0].update(record_count=0,charge_total_usd='0'); self.check('dropped','1')
    def test_intercepted_duplicate(self):
        self.m+=deepcopy(self.m); i,d=self.check('duplicate','-1'); self.assertEqual(sum(x['impact_usd'] for x in i),0)
    def test_propagated_duplicate(self):
        self.m+=deepcopy(self.m); self.r+=deepcopy(self.r); self.d[0].update(record_count=2,charge_total_usd='2'); _,d=self.check('duplicate','-1'); self.assertEqual(d[0]['net_discrepancy_usd'],-1)
    def test_rated_duplicate(self):
        self.r+=deepcopy(self.r); self.check('duplicate','-1')
    def test_mediated_volume(self):
        self.m[0]['bytes_total']=524288; self.r[0].update(rated_volume_mb='.5',amount='.5'); self.d[0]['charge_total_usd']='.5'; self.check('volume_mismatch','.5')
    def test_rated_volume(self):
        self.r[0].update(rated_volume_mb='2',amount='2'); self.check('volume_mismatch','-1')
    def test_unrated(self): self.r=[]; self.check('unrated','1')
    def test_wrong_rate_low(self): self.r[0].update(rate='.5',amount='.5'); self.check('wrong_rate','.5')
    def test_wrong_rate_high(self): self.r[0].update(rate='2',amount='2'); self.check('wrong_rate','-1')
    def test_amount(self): self.r[0]['amount']='.75'; self.check('amount_mismatch','.25')
    def test_dch_gap(self): self.d[0].update(record_count=0,charge_total_usd='0'); self.check('not_sent_to_dch','1')
    def test_dch_excess(self): self.d[0]['record_count']=2; self.check('dch_excess','0')
    def test_dch_charge_only(self): self.d[0]['charge_total_usd']='.25'; self.check('dch_charge_mismatch','.75')
    def test_missing_dch(self):
        self.d=[]; i,d=self.check('missing_dch_summary'); self.assertIsNone(d[0]['net_discrepancy_usd']); self.assertIsNone(i[-1]['impact_usd'])
    def test_missing_tariff(self):
        with self.assertRaisesRegex(ValueError,'Missing tariff'): reconcile(self.n,self.m,self.r,self.d,{})
    def test_duplicate_source(self):
        with self.assertRaisesRegex(ValueError,'Duplicate source'): reconcile(self.n*2,self.m,self.r,self.d,self.t)
    def test_duplicate_dch(self):
        with self.assertRaisesRegex(ValueError,'Duplicate DCH'): reconcile(self.n,self.m,self.r,self.d*2,self.t)
    def test_wrong_partner(self): self.m[0]['partner_id']='Q'; self.check('identity_mismatch','1')
    def test_wrong_rated_partner(self): self.r[0]['partner_id']='Q'; self.check('identity_mismatch','1')
    def test_overlapping_defects(self):
        self.m[0]['bytes_total']=524288; self.r[0].update(rated_volume_mb='.5',rate='.5',amount='.25'); self.d[0]['charge_total_usd']='.25'; i,d=self.check('wrong_rate','.25'); self.assertEqual(sum(x['impact_usd'] for x in i),D('.75'))
    def test_small_payload(self):
        self.n[0]['bytes_total']=self.m[0]['bytes_total']=1024; self.r[0].update(rated_volume_mb='.0009765625',amount='.000977'); self.d[0]['charge_total_usd']='.000977'; i,d=reconcile(self.n,self.m,self.r,self.d,self.t); self.assertEqual(i,[]); self.assertEqual(d[0]['network_usd'],D('.000977'))
    def test_month_fixture(self):
        i,d=reconcile(*load(ROOT/'data')); self.assertEqual(len(d),465); self.assertEqual(sum(x['network_count'] for x in d),10000)
        self.assertEqual(sum(x['net_discrepancy_usd'] for x in d),D('55.112208'))
        self.assertEqual(sum(x['impact_usd'] for x in i),D('55.112208'))
        for cat in ['dropped','duplicate','volume_mismatch','unrated','wrong_rate','not_sent_to_dch']: self.assertIn(cat,{x['category'] for x in i})
if __name__=='__main__': unittest.main()
