#!/usr/bin/env python3
import json, urllib.request, urllib.parse, datetime, pathlib, sys, math

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'data'/'intraday'/'latest.json'
TZ=datetime.timezone(datetime.timedelta(hours=8))
CODES={
 '2330':'tse','009817':'tse','0050':'tse','3711':'tse','3293':'otc',
 '2002':'tse','00878':'tse','00919':'tse','0056':'tse','6592':'tse'
}
from market_hours import trading_day, preopen_wait, market_open, capture_window_state

UA={'User-Agent':'Mozilla/5.0 twstock-ai-monitor official-capture/1.0','Accept':'application/json'}

def n(v):
    try:
        if v is None:return None
        s=str(v).strip().replace(',','').replace('+','')
        if not s or s in ('-','--','---'):return None
        v=float(s)
        return v if math.isfinite(v) else None
    except:return None

def stamp(date,time):
    try:return int(datetime.datetime.strptime(date+time,'%Y%m%d%H:%M:%S').replace(tzinfo=TZ).timestamp()*1000)
    except:return None

def get(url):
    req=urllib.request.Request(url,headers=UA)
    with urllib.request.urlopen(req,timeout=25) as r:return json.loads(r.read().decode('utf-8-sig'))

def load(day):
    try:
        j=json.loads(OUT.read_text(encoding='utf-8'))
        if j.get('date')==day:return j
    except:pass
    return {'date':day,'generatedAt':None,'source':'TWSE MIS official snapshots','stocks':{},'taiex':[]}

def append(arr,p):
    if p is None:return False
    if arr and int(arr[-1].get('stamp',0))>=int(p['stamp']):
        if int(arr[-1].get('stamp',0))==int(p['stamp']):arr[-1]=p
        return False
    arr.append(p)
    return True

def main():
    now=datetime.datetime.now(TZ)
    if not market_open(now):return
    day=now.strftime('%Y%m%d')
    ch=['tse_t00.tw']+[f'{m}_{c}.tw' for c,m in CODES.items()]
    u='https://mis.twse.com.tw/stock/api/getStockInfo.jsp?'+urllib.parse.urlencode({'ex_ch':'|'.join(ch),'json':'1','delay':'0','_':str(int(now.timestamp()*1000))})
    arr=get(u).get('msgArray') or []
    data=load(now.strftime('%Y-%m-%d')); changed=False
    for x in arr:
        d=str(x.get('d') or '')
        if d!=day:continue
        code=str(x.get('c') or '')
        tr=x.get('trade') or {}
        trade_price=n(tr.get('z'))
        price=trade_price if trade_price is not None else n(x.get('z'))
        tm=str((tr.get('t') if trade_price is not None else x.get('t')) or x.get('t') or tr.get('t') or '')
        st=stamp(d,tm)
        if price is None or price<=0 or st is None or st>int(now.timestamp()*1000)+30000:continue
        p={'stamp':st,'close':price,'time':tm,'source':'TWSE MIS'}
        if code=='t00' or str(x.get('ch') or '')=='t00.tw':
            changed=append(data['taiex'],p) or changed
        elif code in CODES:
            changed=append(data['stocks'].setdefault(code,[]),p) or changed
    if changed:
        data['generatedAt']=now.isoformat()
        OUT.parent.mkdir(parents=True,exist_ok=True)
        OUT.write_text(json.dumps(data,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
        print(json.dumps({'ok':True,'date':data['date'],'taiex':len(data['taiex']),'stocks':{k:len(v) for k,v in data['stocks'].items()}},ensure_ascii=False))
    else:print(json.dumps({'ok':True,'changed':False,'date':data['date']},ensure_ascii=False))

def series_coverage(points, now):
    """Count distinct, dated, positive official MIS trades in one series."""
    opening = now.replace(hour=9, minute=0, second=0, microsecond=0)
    closing = opening.replace(hour=13, minute=30)
    closing_grace = closing + datetime.timedelta(minutes=5, seconds=59)
    as_of = min(closing_grace, now + datetime.timedelta(seconds=30))
    dates = set()
    for point in points if isinstance(points, list) else []:
        if not isinstance(point, dict) or point.get('source') != 'TWSE MIS':
            continue
        price = n(point.get('close'))
        if price is None or price <= 0:
            continue
        try:
            quote = datetime.datetime.fromtimestamp(int(point['stamp']) / 1000, TZ)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        if opening <= quote <= as_of:
            dates.add(quote)
    times = sorted(dates)
    largest_gap = max((b - a for a, b in zip(times, times[1:])), default=datetime.timedelta())
    problems = []
    if not times or times[0] > opening + datetime.timedelta(minutes=10):
        problems.append('missing opening coverage (09:00-09:10)')
    if not times or times[-1] < closing - datetime.timedelta(minutes=5):
        problems.append('missing closing coverage (13:25-13:35)')
    if largest_gap > datetime.timedelta(minutes=15):
        problems.append('gap over 15 minutes')
    return {
        'date': now.date().isoformat(),
        'first': times[0].isoformat() if times else None,
        'last': times[-1].isoformat() if times else None,
        'points': len(times),
        'maxGapSeconds': int(largest_gap.total_seconds()),
        'problems': problems,
    }


def session_coverage(data, now):
    date = now.date().isoformat()
    stocks = data.get('stocks')
    if not isinstance(stocks, dict):
        stocks = {}
    if data.get('date') != date:
        data, stocks = {}, {}
    series = {'TAIEX': series_coverage(data.get('taiex'), now)}
    series.update({code: series_coverage(stocks.get(code), now) for code in CODES})
    failed = [code for code, result in series.items() if result['problems']]
    # No classification of suspension or no-trade is made from missing captures.
    return {'date': date, 'series': series, 'failedSeries': failed}


def verify_session():
    now = datetime.datetime.now(TZ)
    result = session_coverage(load(now.date().isoformat()), now)
    if result['failedSeries']:
        print('INCOMPLETE_INTRADAY_SESSION', json.dumps(result), file=sys.stderr)
        return False
    taiex = result['series']['TAIEX']
    print('VERIFIED_INTRADAY_SNAPSHOT', result['date'], 'latest', taiex['last'], 'points', taiex['points'])
    print('VERIFIED_INTRADAY_SESSION', json.dumps(result))
    return True


def self_test():
    day=datetime.datetime(2026,11,26,8,45,tzinfo=TZ)
    assert trading_day(day) and preopen_wait(day) and not market_open(day)
    assert market_open(day.replace(hour=9,minute=0))
    assert market_open(day.replace(hour=13,minute=35))
    assert not market_open(day.replace(hour=13,minute=36))
    assert not preopen_wait(day.replace(hour=9,minute=0))
    assert capture_window_state(day.replace(hour=3,minute=55)) == "before-window"
    assert capture_window_state(day.replace(hour=23,minute=50)) == "after-window"
    assert capture_window_state(day.replace(hour=8,minute=59)) == "warmup"
    assert capture_window_state(day.replace(hour=13,minute=35)) == "capture"
    assert capture_window_state(day.replace(hour=13,minute=36)) == "after-window"
    assert capture_window_state(day.replace(day=28)) == "non-trading-day"
    assert capture_window_state(datetime.datetime(2026,12,25,9,5,tzinfo=TZ)) == "non-trading-day"
    assert not trading_day(day.replace(day=28))
    close = day.replace(hour=13, minute=40)
    start = day.replace(hour=9, minute=0)
    samples = [
        {'stamp': int((start + datetime.timedelta(minutes=offset)).timestamp() * 1000),
         'close': 25000, 'source': 'TWSE MIS'}
        for offset in range(0, 271, 5)
    ]
    audit = lambda points: series_coverage(points, close)
    assert not audit(samples)['problems']
    assert not audit(samples[2:-1])['problems']
    assert 'missing opening coverage (09:00-09:10)' in audit(samples[44:])['problems']
    assert 'missing closing coverage (13:25-13:35)' in audit(samples[:-2])['problems']
    assert 'gap over 15 minutes' in audit(samples[:12] + samples[15:])['problems']
    assert not audit(samples[:12] + samples[14:])['problems']
    assert audit([])['points'] == 0  # A stock-only day cannot pass.
    assert audit([dict(samples[0], source='backup'), dict(samples[0], stamp='bad'),
                  dict(samples[0], close='NaN'), dict(samples[0], stamp=samples[0]['stamp'] - 86400000)])['points'] == 0
    assert audit(list(reversed(samples)) + samples)['points'] == len(samples)
    sample_day = {'date': close.date().isoformat(), 'taiex': samples,
                  'stocks': {code: samples for code in CODES}}
    assert len(session_coverage(sample_day, close)['series']) == 11
    assert not session_coverage(sample_day, close)['failedSeries']
    assert session_coverage(dict(sample_day, stocks={}), close)['failedSeries'] == list(CODES)
    one_missing = {code: points for code, points in sample_day['stocks'].items() if code != '3293'}
    assert session_coverage(dict(sample_day, stocks=one_missing), close)['failedSeries'] == ['3293']
    one_sparse = dict(one_missing, **{'3293': [samples[0], samples[-1]]})
    sparse = session_coverage(dict(sample_day, stocks=one_sparse), close)
    assert sparse['failedSeries'] == ['3293']
    assert sparse['series']['3293']['maxGapSeconds'] == 16200
    assert len(session_coverage(dict(sample_day, date='2026-11-25'), close)['failedSeries']) == 11
    print('INTRADAY_CAPTURE_SESSION_SELFTEST_PASS')

if __name__=='__main__':
    now=datetime.datetime.now(TZ)
    if '--self-test' in sys.argv:self_test();sys.exit(0)
    if '--window-state' in sys.argv:print(capture_window_state(now));sys.exit(0)
    if '--trading-day' in sys.argv:sys.exit(0 if trading_day(now) else 1)
    if '--preopen-wait' in sys.argv:sys.exit(0 if preopen_wait(now) else 1)
    if '--market-open' in sys.argv:sys.exit(0 if market_open(now) else 1)
    if '--verify-session' in sys.argv:sys.exit(0 if verify_session() else 1)
    main()
