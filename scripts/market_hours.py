#!/usr/bin/env python3
"""Taiwan time policy for scheduled market jobs. No network calls."""
import argparse, datetime, os, sys
TZ=datetime.timezone(datetime.timedelta(hours=8))
HOLIDAYS=set('20260101 20260212 20260213 20260216 20260217 20260218 20260219 20260220 20260227 20260403 20260406 20260501 20260619 20260925 20260928 20261009 20261026 20261225 20270101 20270202 20270203 20270204 20270205 20270208 20270209 20270210 20270301 20270405 20270406 20270430 20270609 20270915 20270928 20271011 20271025 20271224 20271231'.split())

def trading_day(now):
    return now.weekday()<5 and now.strftime('%Y%m%d') not in HOLIDAYS

def preopen_wait(now):
    minute=now.hour*60+now.minute
    return trading_day(now) and 8*60+40<=minute<9*60

def market_open(now):
    return trading_day(now) and 9*60<=now.hour*60+now.minute<=13*60+35

def capture_window_state(now):
    """Classify actual Taiwan time, never the delayed cron trigger time."""
    if not trading_day(now):return "non-trading-day"
    if preopen_wait(now):return "warmup"
    if market_open(now):return "capture"
    return "before-window" if now.hour<9 else "after-window"

# Actual execution time, not scheduled cron time. Separate post-close data
# windows from the live market. Explicit workflow_dispatch may run a repair
# outside the automatic schedule, but the intraday collector never does.
WINDOWS = {
    'latest': (8*60, 19*60),
    'dividends': (18*60+30, 22*60),
    'foreign-flow': (15*60, 22*60),
    'preopen-audit': (8*60+30, 9*60),
    'live-browser': (9*60, 13*60+31),
    'integrity': (7*60, 12*60),
}

def allow_job(kind, event, now):
    if kind not in WINDOWS: raise ValueError('unknown job')
    if event == 'workflow_dispatch':return True
    if kind == 'integrity' and event != 'schedule':return True
    if event != 'schedule':return False # source-changing push only runs offline checks
    start,end=WINDOWS[kind]
    minute=now.hour*60+now.minute
    return (kind=='integrity' or trading_day(now)) and start<=minute<end

def self_test():
    day=datetime.datetime(2026,12,18,0,0,tzinfo=TZ)
    def at(h,m):return day.replace(hour=h,minute=m)
    for job in WINDOWS:
        assert not allow_job(job,'schedule',at(3,55))
        assert not allow_job(job,'schedule',at(23,50))
        assert allow_job(job,'workflow_dispatch',at(3,55))
    assert allow_job('latest','schedule',at(14,44))
    assert not allow_job('latest','push',at(14,44))
    assert not allow_job('foreign-flow','push',at(20,40))
    assert allow_job('integrity','push',at(3,55))
    assert allow_job('latest','schedule',at(18,59))
    assert not allow_job('latest','schedule',at(19,0))
    assert allow_job('foreign-flow','schedule',at(20,40))
    assert allow_job('dividends','schedule',at(18,45))
    assert not allow_job('live-browser','schedule',at(13,57))
    assert allow_job('live-browser','schedule',at(9,35))
    assert allow_job('preopen-audit','schedule',at(8,40))
    assert not allow_job('preopen-audit','schedule',at(13,54))
    for job in WINDOWS:
        if job!='integrity':
            assert not allow_job(job,'schedule',day.replace(day=25,hour=9,minute=5))
    assert allow_job('integrity','schedule',day.replace(day=19,hour=7,minute=10))
    print('MARKET_JOB_WINDOWS_SELFTEST_PASS')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('job',nargs='?',choices=WINDOWS)
    parser.add_argument('--event',default=os.environ.get('GITHUB_EVENT_NAME','schedule'))
    parser.add_argument('--self-test',action='store_true')
    parser.add_argument('--github-output',action='store_true')
    args=parser.parse_args()
    if args.self_test:self_test();sys.exit(0)
    if not args.job:parser.error('job required')
    now=datetime.datetime.now(TZ)
    enabled=allow_job(args.job,args.event,now)
    print(('RUN_WINDOW' if enabled else '::notice::SKIPPED_OUTSIDE_JOB_WINDOW')+f' job={args.job} actual={now.isoformat()} event={args.event}')
    if args.github_output:
        with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as f:f.write('run='+str(enabled).lower()+'\n')
    else:sys.exit(0 if enabled else 1)
