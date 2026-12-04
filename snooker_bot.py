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

def open_moviodds(opener, request, kind, timeout=25):
    """Record the HTTP outcome without logging request URLs or headers."""
    status = "transport"
    try:
        response = opener.open(request, timeout=timeout)
        status = response.status
        return response
    except urllib.error.HTTPError as error:
        status = error.code
        raise
    finally:
        print("MOVIODDS_USAGE", datetime.now(timezone.utc).isoformat(), kind, status, flush=True)


def get(path,key):
    req=urllib.request.Request(URL+path,headers={'X-API-Key':key,'Accept':'application/json'})
    kind = path.partition("?")[0].strip("/")
    with open_moviodds(urllib.request.build_opener(NoRedirect()), req, kind) as resp:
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

def send(r,token,chat,persist,receipt_key):
    if r.get(receipt_key) is not None: return False
    text=message(r)
    receipt={'chat_id':str(chat),'message_id':None,'last_text':None}
    r[receipt_key]=receipt
    persist()
    result=telegram_request('sendMessage',token,{'chat_id':chat,'text':text,'disable_web_page_preview':True})
    msg_id=result.get('message_id')
    if type(msg_id) is not int or msg_id<=0: return False
    receipt['message_id']=msg_id
    receipt['last_text']=text
    persist()
    return True

def edit(r,token,chat,persist,receipt_key):
    receipt=r.get(receipt_key)
    if not isinstance(receipt,dict) or not receipt.get('message_id') or not receipt.get('chat_id'): return False
    if receipt_key=='telegram_private' and receipt['chat_id']!=str(chat): return False
    text=message(r)
    if receipt.get('last_text')==text: return False
    telegram_request('editMessageText',token,{'chat_id':receipt['chat_id'],'message_id':receipt['message_id'],'text':text})
    receipt['last_text']=text
    persist()
    return True

def run(state,now,fetch,persist,token='',chat='',*,private_chat='',dry_run=False):
    destinations=[('telegram',chat)] if chat else []
    if private_chat and private_chat!=chat:
        if private_chat.isascii() and private_chat.isdecimal() and not private_chat.startswith('0'):
            destinations.append(('telegram_private',private_chat))
        else:
            print('SNOOKER_TELEGRAM private_chat_invalid')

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
    new=set()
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
                new.add(sid)
    due=any(
        not record['s2_closed'] and any((record.get(key) or {}).get('message_id') for key in ('telegram','telegram_private'))
        for record in state['signals'].values()
    )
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
        if dry_run or not token: continue
        for receipt_key,destination in destinations:
            try:
                if sid in new: send(record,token,destination,persist,receipt_key)
                else: edit(record,token,destination,persist,receipt_key)
            except (urllib.error.HTTPError,urllib.error.URLError,OSError,ValueError) as e:
                print('SNOOKER_TELEGRAM unavailable',receipt_key,type(e).__name__)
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
    private_chat=os.environ.get('TELEGRAM_PRIVATE_CHAT_ID','').strip()
    try: run(state,datetime.now(timezone.utc),lambda p:get(p,key),persist,token or '',chat or '',private_chat=private_chat,dry_run=args.dry_run)
    finally:
        if not args.dry_run: persist()

if __name__=='__main__': main()
