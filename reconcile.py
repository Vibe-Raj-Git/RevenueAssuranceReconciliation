"""Deterministic wholesale revenue assurance. No external dependencies."""
import argparse
import csv
import json
from collections import defaultdict
from datetime import datetime, date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

D = Decimal
ZERO = D('0')
Q = D('0.000001')
MB = D(1048576)  # contract-defined billing MB (MiB)
ROOT = Path(__file__).resolve().parent
NETWORK = ['session_id','imsi','partner_id','start_utc','duration_s','bytes_total']
RATED = ['session_id','partner_id','rated_volume_mb','rate','amount','currency']
DCH = ['partner_id','day','record_count','charge_total_usd']
CATEGORIES = ['dropped','duplicate','volume_mismatch','unrated','wrong_rate','not_sent_to_dch','amount_mismatch','identity_mismatch','unexpected_record','dch_excess','dch_charge_mismatch','missing_dch_summary']

def money(x):
    return D(x).quantize(Q, rounding=ROUND_HALF_UP)

def number(x):
    v = D(str(x))
    if not v.is_finite() or v < 0:
        raise ValueError(f'Invalid nonnegative numeric value: {x}')
    return v

def integer(x):
    v = number(x)
    if v != int(v): raise ValueError(f'Expected integer: {x}')
    return int(v)

def day_of(row):
    t = datetime.fromisoformat(row['start_utc'].replace('Z','+00:00'))
    if t.utcoffset() is None or t.utcoffset().total_seconds() != 0:
        raise ValueError('start_utc must be explicitly UTC')
    return t.date().isoformat()

def read_csv(path, fields):
    with path.open(newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        if not set(fields).issubset(reader.fieldnames or []):
            raise ValueError(f'Missing required columns in {path.name}')
        return list(reader)

def write_csv(path, rows, fields):
    with path.open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader(); w.writerows(rows)

def load(data):
    return (read_csv(data/'network_usage.csv',NETWORK), read_csv(data/'mediated.csv',NETWORK),
            read_csv(data/'rated.csv',RATED), read_csv(data/'dch_tap_out_summary.csv',DCH),
            json.loads((data/'iot_rates.json').read_text()))

def reconcile(network, mediated, rated, dch, rates):
    """Return issues and balances. Signed impact = upstream minus downstream.
    Attribute incremental stage deltas, never cumulative session loss twice.
    Unknown DCH totals remain unknown, not assumed zero.
    """
    def tariff(p):
        if p not in rates: raise ValueError(f'Missing tariff for {p}')
        if rates[p]['currency'] != 'USD': raise ValueError('Only USD supported in this demo')
        return number(rates[p]['rate_per_mb'])
    def volume(r): return D(integer(r['bytes_total']))/MB
    def charge(r): return money(volume(r)*tariff(r['partner_id']))
    def validate_usage(r):
        if not r['session_id'] or not r['partner_id'] or not r['imsi']: raise ValueError('Missing usage identity')
        day_of(r); integer(r['duration_s']); volume(r); tariff(r['partner_id'])
    source = {}
    for r in network:
        validate_usage(r); s=r['session_id']
        if s in source: raise ValueError(f'Duplicate source session {s}')
        source[s]=r
    med=defaultdict(list); rat=defaultdict(list); issues=[]
    # Rated has no timestamp: use source session date, or a unique mediated date for unexpected sessions.
    for r in mediated:
        validate_usage(r); med[r['session_id']].append(r)
    for r in rated:
        tariff(r['partner_id']); number(r['rated_volume_mb']); number(r['rate']); number(r['amount'])
        if r['currency']!='USD': raise ValueError('Non-USD rated amount')
        rat[r['session_id']].append(r)
    def usage_day(s):
        if s in source: return day_of(source[s])
        dates={day_of(r) for r in med[s]}
        if len(dates)==1: return next(iter(dates))
        raise ValueError(f'Cannot resolve rated usage day for {s}')
    totals=defaultdict(lambda: dict(network_count=0,mediated_count=0,rated_count=0,network_usd=ZERO,mediated_usd=ZERO,rated_usd=ZERO))
    def add(stage,p,day,amount):
        t=totals[p,day]; t[stage+'_count']+=1; t[stage+'_usd']+=amount
    def issue(s,p,day,stage,category,impact,detail,known=True):
        issues.append(dict(session_id=s,partner_id=p,day=day,stage=stage,category=category,
                           impact_usd=money(impact) if known else None,description=detail))
    for s in sorted(source.keys() | med.keys() | rat.keys()):
        n=source.get(s); mm=med[s]; rr=rat[s]; day=usage_day(s)
        if n: add('network',n['partner_id'],day,charge(n))
        for m in mm: add('mediated',m['partner_id'],day_of(m),charge(m))
        for r in rr: add('rated',r['partner_id'],day,money(number(r['amount'])))
        # Match one primary mediated record to source. Remaining records are excess.
        # Prefer exact identity/volume match, then stable input order.
        if n and mm:
            primary=min(range(len(mm)),key=lambda i:(mm[i]['partner_id']!=n['partner_id'] or day_of(mm[i])!=day or mm[i]['imsi']!=n['imsi'],volume(mm[i])!=volume(n),i))
            mm=[mm[primary]]+mm[:primary]+mm[primary+1:]
        if n and not mm:
            issue(s,n['partner_id'],day,'network_to_mediation','dropped',charge(n),'Source session absent from mediation')
        elif n and mm:
            m=mm[0]; p=n['partner_id']; mp=m['partner_id']; md=day_of(m)
            if (p,day)!=(mp,md):
                issue(s,p,day,'network_to_mediation','identity_mismatch',charge(n),'Expected partner/day allocation missing')
                issue(s,mp,md,'network_to_mediation','identity_mismatch',-charge(m),'Usage allocated to wrong partner/day')
            else:
                if m['imsi']!=n['imsi'] or m['duration_s']!=n['duration_s']:
                    issue(s,p,day,'network_to_mediation','identity_mismatch',ZERO,'IMSI or duration differs from source')
                if volume(m)!=volume(n):
                    issue(s,p,day,'network_to_mediation','volume_mismatch',charge(n)-charge(m),'Mediated bytes differ from source')
        elif mm:
            m=mm[0]; issue(s,m['partner_id'],day_of(m),'network_to_mediation','unexpected_record',-charge(m),'No source session')
        for m in mm[1:]:
            issue(s,m['partner_id'],day_of(m),'network_to_mediation','duplicate',-charge(m),'Extra mediated occurrence')
        # Match mediated and rated occurrences. A removed duplicate is an offset, not a second loss.
        # Exact partner/day and volume first; residual pairs in stable order.
        remaining=list(rr)
        for i,m in enumerate(mm):
            p=m['partner_id']; md=day_of(m); expected=charge(m)
            if not remaining:
                issue(s,p,md,'mediation_to_rating','duplicate' if i else 'unrated',expected,
                      'Extra mediated occurrence not rated (intercepted exposure)' if i else 'Mediated occurrence absent from rating')
                continue
            j=min(range(len(remaining)),key=lambda j:(remaining[j]['partner_id']!=p,number(remaining[j]['rated_volume_mb'])!=volume(m),j))
            r=remaining.pop(j); rp=r['partner_id']; rv=number(r['rated_volume_mb']); ar=number(r['rate']); actual=money(number(r['amount']))
            if (p,md)!=(rp,day):
                issue(s,p,md,'mediation_to_rating','identity_mismatch',expected,'Expected rating allocation missing')
                issue(s,rp,day,'mediation_to_rating','identity_mismatch',-actual,'Rating allocated to wrong partner/day')
                continue
            at_expected_rate=money(rv*tariff(p)); at_applied_rate=money(rv*ar)
            if rv!=volume(m): issue(s,p,day,'mediation_to_rating','volume_mismatch',expected-at_expected_rate,'Rated volume differs from mediated bytes')
            if ar!=tariff(p): issue(s,p,day,'mediation_to_rating','wrong_rate',at_expected_rate-at_applied_rate,'Applied tariff differs from agreement')
            if actual!=at_applied_rate: issue(s,p,day,'mediation_to_rating','amount_mismatch',at_applied_rate-actual,'Amount differs from rated volume times applied rate')
        for r in remaining:
            issue(s,r['partner_id'],day,'mediation_to_rating','duplicate' if mm or len(rr)>1 else 'unexpected_record',-money(number(r['amount'])),'Rated occurrence has no matching mediated occurrence')
    reported={}
    for r in dch:
        p=r['partner_id']; tariff(p); day=date.fromisoformat(r['day']).isoformat(); key=(p,day)
        if key in reported: raise ValueError(f'Duplicate DCH summary {key}')
        reported[key]=(integer(r['record_count']),money(number(r['charge_total_usd'])))
    daily=[]
    for p,day in sorted(totals.keys() | reported.keys()):
        t=totals[p,day]; dc,da=reported.get((p,day),(None,None)); rc=t['rated_count']; ra=t['rated_usd']
        if dc is None:
            issue('AGG',p,day,'rating_to_dch','missing_dch_summary',ZERO,'No summary; financial result unknown',False)
        elif dc!=rc or da!=ra:
            cat='not_sent_to_dch' if dc<rc else 'dch_excess' if dc>rc else 'dch_charge_mismatch'
            issue('AGG',p,day,'rating_to_dch',cat,ra-da,f'Rated count {rc}, DCH count {dc}; cause requires record-level evidence')
        daily.append(dict(partner_id=p,day=day,**t,dch_count=dc,dch_usd=da,
                          network_to_mediation_count=t['network_count']-t['mediated_count'],
                          mediation_to_rating_count=t['mediated_count']-rc,
                          rating_to_dch_count=None if dc is None else rc-dc,
                          network_to_mediation_usd=t['network_usd']-t['mediated_usd'],
                          mediation_to_rating_usd=t['mediated_usd']-ra,
                          rating_to_dch_usd=None if da is None else ra-da,
                          net_discrepancy_usd=None if da is None else t['network_usd']-da))
    # Independently verify issue allocations equal each stage balance for every partner/day.
    allocated=defaultdict(lambda:ZERO)
    for x in issues:
        if x['impact_usd'] is not None: allocated[x['partner_id'],x['day'],x['stage']]+=x['impact_usd']
    for row in daily:
        for stage in ('network_to_mediation','mediation_to_rating','rating_to_dch'):
            v=row[stage+'_usd']
            if v is not None and allocated[row['partner_id'],row['day'],stage]!=v:
                raise AssertionError(f'Unbalanced issue allocation: {row["partner_id"]} {row["day"]} {stage}')
    return issues,daily

def summarize(issues, field):
    groups=defaultdict(lambda:dict(issue_count=0,unknown_count=0,positive_stage_delta_usd=ZERO,negative_stage_delta_usd=ZERO,net_stage_delta_usd=ZERO))
    for i in issues:
        g=groups[i[field]]; g['issue_count']+=1; v=i['impact_usd']
        if v is None: g['unknown_count']+=1; continue
        g['positive_stage_delta_usd']+=max(v,ZERO); g['negative_stage_delta_usd']+=max(-v,ZERO); g['net_stage_delta_usd']+=v
    return [{field:k,**v} for k,v in sorted(groups.items())]

def run(data, reports):
    issues,daily=reconcile(*load(data)); reports.mkdir(parents=True,exist_ok=True)
    fields=['session_id','partner_id','day','stage','category','impact_usd','description']
    write_csv(reports/'issues_detail.csv',issues,fields)
    write_csv(reports/'daily_reconciliation.csv',daily,list(daily[0]) if daily else ['partner_id','day'])
    for field,name in [('category','leakage_by_category.csv'),('partner_id','leakage_by_partner.csv')]:
        write_csv(reports/name,summarize(issues,field),[field,'issue_count','unknown_count','positive_stage_delta_usd','negative_stage_delta_usd','net_stage_delta_usd'])
    top=sorted((x for x in issues if x['impact_usd'] is not None),key=lambda x:abs(x['impact_usd']),reverse=True)[:10]
    write_csv(reports/'top_10_issues.csv',top,fields)
    known=[r for r in daily if r['dch_usd'] is not None]; missing=[r for r in daily if r['dch_usd'] is None]
    result=dict(network_records=sum(r['network_count'] for r in daily),mediated_records=sum(r['mediated_count'] for r in daily),rated_records=sum(r['rated_count'] for r in daily),dch_records_reported=sum(r['dch_count'] for r in known),partner_days=len(daily),missing_dch_summaries=len(missing),issue_count=len(issues),expected_network_usd=sum((r['network_usd'] for r in daily),ZERO),rated_usd=sum((r['rated_usd'] for r in daily),ZERO),expected_for_reported_days_usd=sum((r['network_usd'] for r in known),ZERO),dch_reported_usd=sum((r['dch_usd'] for r in known),ZERO),net_discrepancy_known_days_usd=sum((r['net_discrepancy_usd'] for r in known),ZERO),net_undercharge_partner_days_usd=sum((max(r['net_discrepancy_usd'],ZERO) for r in known),ZERO),net_overcharge_partner_days_usd=sum((max(-r['net_discrepancy_usd'],ZERO) for r in known),ZERO),rated_value_missing_summary_usd=sum((r['rated_usd'] for r in missing),ZERO))
    result['complete_month_net_discrepancy_usd']=None if missing else result['net_discrepancy_known_days_usd']
    (reports/'reconciliation_summary.json').write_text(json.dumps(result,default=str,indent=2)+'\n')
    print(json.dumps(result,default=str,indent=2)); return result

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--data',type=Path,default=ROOT/'data'); parser.add_argument('--reports',type=Path,default=ROOT/'reports'); args=parser.parse_args(); run(args.data,args.reports)
