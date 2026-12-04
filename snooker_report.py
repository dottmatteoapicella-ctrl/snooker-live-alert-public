"""Daily and monthly channel report, confirmed messages only."""
import argparse
import os
from collections import defaultdict
from datetime import datetime,timedelta,timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from snooker_bot import telegram_request
from snooker_state import load,save
from snooker_strategy import time_utc

ROME=ZoneInfo('Europe/Rome')

def period(now,kind):
    today=now.astimezone(ROME).date()
    if kind=='daily':
        start=today-timedelta(days=1)
        return start.isoformat(),(start+timedelta(days=1)).isoformat(),f'giornaliero · {start.isoformat()}'
    if kind=='monthly':
        end=today.replace(day=1)
        start=(end-timedelta(days=1)).replace(day=1)
        return start.isoformat(),end.isoformat(),f'mensile · {start:%Y-%m}'
    raise ValueError('kind')

def prepare(state,now,kind,chat):
    start,end,label=period(now,kind)
    groups=defaultdict(lambda:{'yes':0,'no':0,'unknown':0,'pending':0})
    counted=0
    for record in state['signals'].values():
        telegram=record.get('telegram')
        if not isinstance(telegram,dict) or telegram.get('chat_id')!=str(chat) or type(telegram.get('message_id')) is not int: continue
        sent=time_utc(record.get('observed_at'))
        if not sent or not start<=sent.astimezone(ROME).date().isoformat()<end: continue
        counted+=1
        fmt=record.get('format') or 'formato sconosciuto'
        for k in ('s1','s2'):
            val=record[k]
            status='yes' if val is True else 'no' if val is False else ('unknown' if record[k+'_closed'] else 'pending')
            groups[(k.upper(),fmt)][status]+=1
    lines=[f'🎱 SNOOKER · Report {label}',f'Alert pubblicati: {counted}']
    if not groups: lines.append('Nessun alert confermato nel periodo.')
    for (strat,fmt),g in sorted(groups.items()):
        verified=g['yes']+g['no']
        rate=f'{100*g["yes"]/verified:.1f}%' if verified else 'n.d.'
        lines.append(f'{strat} · {fmt}: ✅ {g["yes"]} · ❌ {g["no"]} · ⏳ {g["pending"]} · ⚪ {g["unknown"]} · successo {rate}')
    return '\n'.join(lines)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('kind',choices=('daily','monthly'))
    parser.add_argument('--preview',action='store_true')
    args=parser.parse_args()
    key=os.environ.get('SNOOKER_STATE_KEY')
    chat=os.environ.get('TELEGRAM_CHANNEL_ID')
    token=os.environ.get('TELEGRAM_BOT_TOKEN')
    if not (key and chat) or (not args.preview and not token): raise SystemExit('Missing report secrets')
    now=datetime.now(timezone.utc)
    path=Path('snooker_state.enc')
    state=load(path,key)
    start,_,_=period(now,args.kind)
    receipt_key=args.kind+':'+start
    report=prepare(state,now,args.kind,chat)
    if args.preview:
        print(report)
        return
    receipts=state.setdefault('reports',{})
    if receipt_key in receipts:
        print('SNOOKER_REPORT already_reserved',receipt_key)
        return
    receipts[receipt_key]={'status':'reserved','at':now.isoformat()}
    save(path,key,state)
    result=telegram_request('sendMessage',token,{'chat_id':chat,'text':report})
    msg_id=result.get('message_id')
    if type(msg_id) is int and msg_id>0:
        receipts[receipt_key]={'status':'sent','message_id':msg_id,'at':now.isoformat()}
        save(path,key,state)
        print('SNOOKER_REPORT sent',receipt_key)

if __name__=='__main__': main()
