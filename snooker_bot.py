"""Snooker polling and Telegram signal lifecycle."""
import argparse
import json
import os
from datetime import datetime,timedelta,timezone
from pathlib import Path
import urllib.error
import urllib.request
from snooker_state import load,save
from snooker_strategy import prematch,new_signal,live_update,settle,stats,time_utc

URL='https://moviodds.com'

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def get(path,key):
    req=urllib.request.Request(URL+path,headers={'X-API-Key':key,'Accept':'application/json'})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=25) as resp:
        payload=json.load(resp)
    if not isinstance(payload,dict): raise ValueError('Malformed response')
    return payload

def telegram_request(method,token,body):
    data=json.dumps(body).encode()
    req=urllib.request.Request('https://api.telegram.org/bot'+token+'/'+method,data=data,headers={'Content-Type':'application/json'})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=20) as resp:
        payload=json.load(resp)
    if payload.get('ok') is not True: raise ValueError('Telegram response not OK')
    return payload.get('result',{})

def message(r):
    fav=r['favorite']
    pair=r['players']
    fmt=r.get('format') or 'formato non verificato'
    def icon(which):
        status=r[which]
        if status is True: return '✅ Sì'
        if status is False: return '❌ No'
        return '⚪ Non verificabile' if r[which+'_closed'] else '⏳ In attesa'
    return (f'🎱 SNOOKER S1 / S2 · {pair[0]} – {pair[1]}\n'
            f'Favorito pre-match: {pair[fav]} · quota {r["favorite_odds"]:.2f}\n'
            f'Segnale: favorito sotto 0–1 · {fmt}\n\n'
            f'S1 · Recupera immediatamente 1–1: {icon("s1")}\n'
            f'S2 · Vince la partita: {icon("s2")}')

def send(r,token,chat,persist):
    if r.get('telegram') is not None: return False
    r['telegram']={'chat_id':str(chat),'message_id':None,'last_text':None}
    persist()
    result=telegram_request('sendMessage',token,{'chat_id':chat,'text':message(r),'disable_web_page_preview':True})
    msg_id=result.get('message_id')
    if type(msg_id) is not int or msg_id<=0: return False
    r['telegram']['message_id']=msg_id
    r['telegram']['last_text']=message(r)
    persist()
    return True

def edit(r,token,persist):
    t=r.get('telegram')
    if not isinstance(t,dict) or not t.get('message_id') or not t.get('chat_id') or t.get('last_text')==message(r): return False
    telegram_request('editMessageText',token,{'chat_id':t['chat_id'],'message_id':t['message_id'],'text':message(r)})
    t['last_text']=message(r)
    persist()
    return True

def run(state,now,fetch,persist,token='',chat='',*,dry_run=False):
    budget=state['budget']
    day=now.date().isoformat()
    if budget.get('day')!=day: budget.update(day=day,odds=0,results=0)
    if budget['odds']>=48 or budget.get('odds_slot')==int(now.timestamp())//1200:
        print('SNOOKER_BUDGET odds_skip')
        return
    budget['odds']+=1
    budget['odds_slot']=int(now.timestamp())//1200
    if not dry_run: persist()
    data=fetch('/odds?sport=snooker')
    rows=data.get('matches')
    if not isinstance(rows,list): raise ValueError('No matches array')
    new=[]
    for row in rows:
        if not isinstance(row,dict): continue
        p=prematch(row,now)
        if p: state['prematch'][p['id']]=p
        sid=str(row.get('id',''))
        if sid in state['signals']:
            live_update(state['signals'][sid],row,now)
        elif sid in state['prematch']:
            sig=new_signal(row,state['prematch'][sid],now)
            if sig:
                state['signals'][sid]=sig
                new.append(sig)
    due=any(not x['s2_closed'] and x.get('telegram',{}).get('message_id') for x in state['signals'].values() if x.get('telegram'))
    results=[]
    if due and budget['results']<4 and budget.get('results_slot')!=int(now.timestamp())//5400:
        budget['results']+=1
        budget['results_slot']=int(now.timestamp())//5400
        if not dry_run: persist()
        payload=fetch('/results?sport=snooker')
        if not isinstance(payload.get('results'),list): raise ValueError('No results array')
        results=payload['results']
    by_id={str(r.get('fixture_id')):r for r in results if isinstance(r,dict)}
    for sid,record in state['signals'].items():
        if sid in by_id: settle(record,by_id[sid],now)
        if time_utc(record['observed_at'])<now-timedelta(days=3) and not record['s2_closed']:
            record['s2_closed']=True
            if not record['s1_closed']: record['s1_closed']=True
        if dry_run or not token or not chat: continue
        try:
            if record in new: send(record,token,chat,persist)
            else: edit(record,token,persist)
        except (urllib.error.HTTPError,urllib.error.URLError,OSError,ValueError) as e:
            print('SNOOKER_TELEGRAM unavailable',type(e).__name__)
    for sid,p in list(state['prematch'].items()):
        start=time_utc(p.get('kickoff'))
        if not start or start<now-timedelta(days=2): del state['prematch'][sid]
    print('SNOOKER_SCAN',json.dumps({'rows':len(rows),'prematch_cached':len(state['prematch']),'new_signals':len(new),'stats':stats(state['signals']),'odds_calls_today':budget['odds'],'results_calls_today':budget['results']}))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args()
    key=os.environ.get('MOVIODDS_API_KEY')
    cipher=os.environ.get('SNOOKER_STATE_KEY')
    if not key or not cipher: raise SystemExit('Missing MOVIODDS_API_KEY / SNOOKER_STATE_KEY secrets')
    token,chat=os.environ.get('TELEGRAM_BOT_TOKEN'),os.environ.get('TELEGRAM_CHANNEL_ID')
    if not args.dry_run and not (token and chat): raise SystemExit('Missing Telegram channel secrets (no alerts sent)')
    state_path=Path('snooker_state.enc')
    state=load(state_path,cipher)
    def persist(): save(state_path,cipher,state)
    try: run(state,datetime.now(timezone.utc),lambda p:get(p,key),persist,token or '',chat or '',dry_run=args.dry_run)
    finally:
        if not args.dry_run: persist()

if __name__=='__main__': main()
