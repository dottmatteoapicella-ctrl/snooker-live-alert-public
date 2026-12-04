"""Fail-closed Snooker S1/S2 rules."""
from datetime import datetime, timedelta, timezone
import math
import re

def time_utc(raw):
    if not isinstance(raw, str): return None
    try:
        d=datetime.fromisoformat(raw.replace('Z','+00:00'))
        return d.astimezone(timezone.utc) if d.tzinfo else None
    except ValueError: return None

def player(raw):
    if isinstance(raw,dict): raw=raw.get('name')
    return ' '.join(raw.split()).casefold() if isinstance(raw,str) else ''

def names(row):
    return [player(row.get('home')),player(row.get('away'))]

def frames(raw):
    if not isinstance(raw,str): return None
    m=re.fullmatch(r'\s*(\d{1,2})\s*[-:]\s*(\d{1,2})\s*',raw)
    return [int(m[1]),int(m[2])] if m else None

def fixture_id(row):
    x=row.get('id')
    return str(x) if type(x) in (str,int) and str(x).strip() else None

def extract_quotes(row,now):
    found={}
    pair=names(row)
    if not all(pair) or pair[0]==pair[1]: return None
    for q in row.get('quotes',[]) if isinstance(row.get('quotes'),list) else []:
        if not isinstance(q,dict) or q.get('suspended') is True: continue
        group=str(q.get('group_name','')).strip().casefold()
        line=str(q.get('line') or '').strip().casefold()
        market=str(q.get('market_name') or '').strip().casefold()
        win=(group in ('match winner','match result','to win match','match betting') and line in ('','to win','winner','match winner')) or (group=='match' and line in ('to win','winner')) or (market in ('match winner','to win match') and line in ('','to win','winner'))
        if not win or q.get('phase') not in (None,'','prematch','pre_match'): continue
        side=player(q.get('side'))
        price=q.get('odds_dec')
        stamp=time_utc(q.get('ts'))
        if side not in pair or type(price) not in (int,float) or not math.isfinite(price) or price<=1 or not stamp or not timedelta(0)<=now-stamp<=timedelta(hours=2): continue
        if side in found and found[side]!=price: return None
        found[side]=price
    if len(found)!=2 or found[pair[0]]==found[pair[1]]: return None
    return [found[n] for n in pair]

def prematch(row,now):
    if not isinstance(row,dict) or row.get('in_play') is not False or row.get('stale') is True: return None
    kickoff=time_utc(row.get('kickoff_utc'))
    polled=time_utc(row.get('polled_at'))
    pair=names(row)
    if not fixture_id(row) or not kickoff or kickoff<=now or not polled or not timedelta(0)<=now-polled<=timedelta(minutes=5) or not all(pair) or pair[0]==pair[1]: return None
    prices=extract_quotes(row,now)
    if not prices: return None
    favorite=0 if prices[0]<prices[1] else 1
    if not 1.30<=prices[favorite]<=1.80: return None
    return {'id':fixture_id(row),'players':pair,'kickoff':kickoff.isoformat(),'captured':now.isoformat(),'favorite':favorite,'favorite_odds':prices[favorite],'prices':prices,'format':row.get('format') if isinstance(row.get('format'),str) else None}

def live(row,record,now):
    if not isinstance(row,dict) or not isinstance(record,dict) or row.get('in_play') is not True or row.get('stale') is True or fixture_id(row)!=record['id'] or names(row)!=record['players']: return None
    kickoff=time_utc(row.get('kickoff_utc'))
    initial=time_utc(record['kickoff'])
    polled=time_utc(row.get('polled_at'))
    if not kickoff or not initial or abs(kickoff-initial)>timedelta(minutes=15) or not polled or not timedelta(0)<=now-polled<=timedelta(seconds=90): return None
    return frames(row.get('score'))

def new_signal(row,record,now):
    score=live(row,record,now)
    fav=record['favorite']
    if score is None or score[fav]!=0 or score[1-fav]!=1: return None
    return dict(id=record['id'],players=record['players'],kickoff=record['kickoff'],favorite=fav,favorite_odds=record['favorite_odds'],format=record['format'],observed_at=now.isoformat(),start_score=score,latest_score=score,s1=None,s2=None,s1_closed=False,s2_closed=False,telegram=None)

def live_update(signal,row,now):
    if signal['s1_closed']: return False
    score=live(row,signal,now)
    if score is None or any(x<y for x,y in zip(score,signal['latest_score'])): return False
    fav=signal['favorite']
    old=signal['latest_score']
    signal['latest_score']=score
    changed=False
    if score[fav]>=1 and score[1-fav]==1:
        signal['s1']=True
        signal['s1_closed']=True
        changed=True
    elif score[fav]==0 and score[1-fav]>=2:
        signal['s1']=False
        signal['s1_closed']=True
        changed=True
    elif old!=score and score[fav]>=1 and score[1-fav]>=2:
        signal['s1_closed']=True
        changed=True
    return changed

def settle(signal,result,now):
    if not isinstance(result,dict) or result.get('status')!='finished' or str(result.get('fixture_id'))!=signal['id'] or names(result)!=signal['players']: return False
    finished=time_utc(result.get('finished_at'))
    observed=time_utc(signal.get('observed_at'))
    score=frames(result.get('final_score'))
    if not finished or not observed or finished<observed or finished>now or not score or score[0]==score[1] or any(x<y for x,y in zip(score,signal['latest_score'])): return False
    if signal['s2_closed']: return False
    fav=signal['favorite']
    signal['s2']=score[fav]>score[1-fav]
    signal['s2_closed']=True
    if not signal['s1_closed']:
        signal['s1']=False if score[fav]==0 and score[1-fav]>=2 else None
        signal['s1_closed']=True
    signal['final_score']=score
    return True

def stats(signals):
    out={'S1':{'yes':0,'no':0,'unknown':0,'pending':0},'S2':{'yes':0,'no':0,'unknown':0,'pending':0}}
    for r in signals.values():
        for key in ('S1','S2'):
            value=r[key.lower()]
            status='yes' if value is True else 'no' if value is False else ('unknown' if r[key.lower()+'_closed'] else 'pending')
            out[key][status]+=1
    return out
