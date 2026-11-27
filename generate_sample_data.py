"""Create 10,000 deterministic synthetic sessions over October 2026."""
import random, json
from collections import defaultdict
from datetime import date, timedelta
from reconcile import ROOT, D, MB, money, write_csv, NETWORK, RATED, DCH

def generate(out=ROOT/'data'):
    out.mkdir(parents=True,exist_ok=True); rng=random.Random(42)
    partners=[f'PART{i:02d}' for i in range(1,16)]
    rates={p:{'rate_per_mb':str(D(i+2)/100),'currency':'USD'} for i,p in enumerate(partners)}
    n=[]; m=[]; r=[]; defects=[]
    for i in range(10000):
        p=partners[i%15]; day=date(2026,10,1)+timedelta(days=(i//15)%31)
        # Exact binary fractions, including 1 KiB sensor payloads.
        size=rng.randint(1,512)*1024 if i%3 else rng.randint(1,200)*1048576
        row=dict(session_id=f'S{i+1:06d}',imsi=f'00101{i+1:010d}',partner_id=p,start_utc=f'{day}T{rng.randrange(24):02d}:00:00Z',duration_s=rng.randint(1,3600),bytes_total=size)
        n.append(row); kind=None
        if i<20: kind='dropped'
        elif i<35: kind='duplicate'
        elif i<55: kind='volume_mismatch'
        elif i<65: kind='unrated'
        elif i<80: kind='wrong_rate'
        if kind: defects.append(dict(session_id=row['session_id'],partner_id=p,day=str(day),defect=kind))
        if kind=='dropped': continue
        med=dict(row)
        if kind=='volume_mismatch': med['bytes_total']=size//2 if i%2 else size*2
        m.append(med)
        if kind=='duplicate': m.append(dict(med))
        if kind=='unrated': continue
        v=D(med['bytes_total'])/MB; rate=D(rates[p]['rate_per_mb'])
        if kind=='wrong_rate': rate=rate/2 if i%2 else rate*2
        rated=dict(session_id=row['session_id'],partner_id=p,rated_volume_mb=str(v),rate=str(rate),amount=str(money(v*rate)),currency='USD')
        r.append(rated)
        # Some duplicates propagate; others are intercepted.
        if kind=='duplicate' and i%2==0: r.append(dict(rated))
    days={x['session_id']:x['start_utc'][:10] for x in n}; sums=defaultdict(lambda:[0,D(0)])
    for x in n: sums[x['partner_id'],days[x['session_id']]]
    for x in r:
        k=(x['partner_id'],days[x['session_id']]); sums[k][0]+=1; sums[k][1]+=D(x['amount'])
    # Remove ten distinct rated sessions from the DCH aggregate only.
    used=set()
    for x in r[100:]:
        k=(x['partner_id'],days[x['session_id']])
        if k in used: continue
        used.add(k); sums[k][0]-=1; sums[k][1]-=D(x['amount'])
        defects.append(dict(session_id=x['session_id'],partner_id=k[0],day=k[1],defect='not_sent_to_dch'))
        if len(used)==10: break
    dch=[dict(partner_id=p,day=d,record_count=c,charge_total_usd=str(a)) for (p,d),(c,a) in sorted(sums.items())]
    for name,rows,fields in [('network_usage.csv',n,NETWORK),('mediated.csv',m,NETWORK),('rated.csv',r,RATED),('dch_tap_out_summary.csv',dch,DCH)]: write_csv(out/name,rows,fields)
    (out/'iot_rates.json').write_text(json.dumps(rates,indent=2)+'\n')
    write_csv(out/'injected_defects.csv',defects,['session_id','partner_id','day','defect'])
if __name__=='__main__': generate()
