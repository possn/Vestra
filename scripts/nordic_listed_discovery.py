"""Research-only Nasdaq Nordic issuer discovery from official monthly reports.

Official notices are pinned by published month; never treat an expired report
as current. Monthly instrument listings establish identity, not current cap.
Current quote price times shares and reference-date FX establish the cap unit.
"""
from collections import defaultdict,Counter
from datetime import date,datetime,timedelta,timezone
from hashlib import sha256
from io import BytesIO
import json,math,re,xml.etree.ElementTree as ET
from urllib.request import Request,urlopen
from uk_canada_listed_discovery import screen,_valid_isin

POLICY='nordic_primary_equity_discovery_v1'
STATS='https://www.nasdaq.com/european-market-activity/news/statistics'
FX_URL='https://www.nationalbanken.dk/api/currencyratesxml?lang=en'
REPORTS={
 'main':{'notice':'https://view.news.eu.nasdaq.com/view?id=b505f7adc2dff473e44117f32a31dbbba&lang=en&src=notices','attachment':'https://attachment.news.eu.nasdaq.com/a51235e9db3f58ad89acdf01795852b9e','month':'November 2026','asof':'2026-11-30'},
 'first_north':{'notice':'https://view.news.eu.nasdaq.com/view?id=bd794514b7f5632d96af2bd1916123c39&lang=en&src=notices','attachment':'https://attachment.news.eu.nasdaq.com/a92cb2bbe248264c836dbc928e61c5e45','month':'November 2026','asof':'2026-11-30'},
}
VENUES={'STO':('SEK','Sweden','.ST','se'),'CPH':('DKK','Denmark','.CO','dk'),'HEL':('EUR','Finland','.HE','fi'),'ICE':('ISK','Iceland','.IC','is')}

def fetch(url,limit):
    with urlopen(Request(url,headers={'User-Agent':'Vestra public listed-security identity'}),timeout=30) as resp:raw=resp.read(limit+1)
    if not 0<len(raw)<=limit:raise ValueError('invalid official source size')
    return raw

def name_key(v):
    if not isinstance(v,str):return ''
    v=re.sub(r'\s*\(publ\)\s*$', '',v,flags=re.I)
    return ''.join(c for c in v.casefold() if c.isalnum())

def parse_fx(raw,now):
    root=ET.fromstring(raw); days=root.findall('dailyrates')
    if root.tag!='exchangerates' or root.get('author')!='Danmarks Nationalbank' or root.get('refcur')!='DKK' or len(days)!=1:raise ValueError('unexpected FX source')
    day=days[0];stamp=date.fromisoformat(day.attrib['id'])
    if not 0<=(now.date()-stamp).days<=7:raise ValueError('stale FX')
    rates={}
    for r in day.findall('currency'):
        code=r.attrib['code'];value=float(r.attrib['rate'])
        if code in rates or not math.isfinite(value) or value<=0:raise ValueError('bad FX observation')
        rates[code]=value
    expected={'USD','SEK','EUR','ISK'}
    if not expected<=rates.keys():raise ValueError('missing current FX currencies')
    # The official page defines its rate as DKK per 100 foreign units.
    usd={k:rates[k]/rates['USD'] for k in expected-{'USD'}}; usd['DKK']=100/rates['USD']
    return {'reference_date':stamp.isoformat(),'source':FX_URL,'dkk_per_100':{k:rates[k] for k in sorted(expected)},'usd_per_native':usd}

def report_rows(raw,typ,report,now):
    asof=date.fromisoformat(report['asof'])
    if not 0<=(now.date()-asof).days<=45:raise ValueError('official monthly report expired')
    import openpyxl
    b=openpyxl.load_workbook(BytesIO(raw),read_only=True,data_only=True)
    try:
        fn=typ=='first_north'; d=list(b['Instrument Trading Details'].values);c=list(b['Company Trading ' if fn else 'Company Trading'].values);contents=list(b['Contents'].values)
        if contents[0][2]!=report['month'] or contents[0][0]!=('First North Nordic Equity Trading' if fn else 'Main Market Equity Trading'):raise ValueError('report period/scope mismatch')
        h=d[7 if fn else 6]; fields={0:'Instrument',1:'Issuer \nCode' if fn else 'Company \nCode',2:'Orderbook \nCode',4 if fn else 3:'ISIN',6 if fn else 4:'Instrument \nType',17 if fn else 13:'Curr-\nency',19 if fn else 15:'Issuer Country',21 if fn else 16:'Delisted',23 if fn else 17:'No of Shares\nListed',32 if fn else 21:'Total\nTurnover'}
        if any(h[i]!=v for i,v in fields.items()) or (not fn and h[14]!='Loca-\ntion'):raise ValueError('report instrument schema changed')
        companies=defaultdict(list)
        for r in c[4 if fn else 6:]:
            if isinstance(r[0],str) and isinstance(r[1],str) and type(r[2]) in (int,float):companies[r[1]].append(r[0])
        location=defaultdict(list)
        if fn:
            table=list(b['First North Trading Details'].values)
            if table[6][2:6]!=('Issuer code','Orderbook code','Location','Currency'):raise ValueError('First North location schema changed')
            for r in table[7:]:
                if isinstance(r[2],str) and isinstance(r[3],str) and r[4] in VENUES:location[(r[2],r[3],r[5])].append(r[4])
        result=[];counts=Counter()
        for r in d[8 if fn else 7:]:
            instrument,issuer,code,isin,kind,currency,country,delisted,shares,cap,turnover=(r[0],r[1],r[2],r[4],r[6],r[17],r[19],r[21],r[23],r[25],r[32]) if fn else (r[0],r[1],r[2],r[3],r[4],r[13],r[15],r[16],r[17],r[18],r[21])
            if kind!='Stock' or delisted is not None:continue
            counts['non_delisted_stock']+=1
            if fn:
                loc=location.get((issuer,code,currency),[])
                if len(loc)!=1:continue
                ex=loc[0]
            else:ex=r[14]
            if ex not in VENUES or (currency,country)!=VENUES[ex][:2]:continue
            counts['domestic_venue_currency']+=1
            if not _valid_isin(isin) or not isinstance(code,str) or not re.fullmatch(r'[A-Z0-9.-]+( [A-D])?',code):continue
            if len(companies[issuer])!=1 or not isinstance(instrument,str):continue
            counts['exact_source_issuer_isin']+=1
            result.append({'ticker':code.replace(' ','-')+VENUES[ex][2],'issuer':issuer,'official_issuer':companies[issuer][0],'instrument_name':instrument,'orderbook_code':code,'isin':isin,'exchange':ex,'currency':currency,'domicile':country,'source_market':typ,'reported_class_shares':shares,'reported_class_cap':cap,'reported_turnover':turnover,'source_report_asof':report['asof']})
        if counts['non_delisted_stock']<100 or counts['exact_source_issuer_isin']<100:raise ValueError('incomplete monthly source')
        return result,dict(counts)
    finally:b.close()

def verified_matches(roster,source_quotes,fx,canonical):
    by=defaultdict(list); qby=defaultdict(list)
    for r in roster:by[r['ticker']].append(r)
    for q in source_quotes:
        if isinstance(q,dict) and isinstance(q.get('symbol'),str):qby[q['symbol']].append(q)
    known={r['ticker'] for r in canonical['stocks']};existing_issuers={r['issuer'] for r in roster if r['ticker'] in known};matches=defaultdict(list);rejections=Counter()
    for ticker,rs in by.items():
        if len(rs)!=1 or len(qby.get(ticker,[]))!=1:rejections['ambiguous_or_unobserved']+=1;continue
        r=rs[0];q=qby[ticker][0];curr=r['currency'];rate=fx['usd_per_native'][curr];cap,price,shares=(q.get(k) for k in ('marketCap','regularMarketPrice','sharesOutstanding'))
        if q.get('exchange')!=r['exchange'] or q.get('currency')!=curr or q.get('quoteType')!='EQUITY':rejections['current_identity_conflict']+=1;continue
        if not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in (cap,price,shares)):rejections['missing_cap_units']+=1;continue
        if cap*rate<300_000_000:rejections['below_usd_cap']+=1;continue
        ratio=cap/(price*shares)
        if not .9<=ratio<=1.1:rejections['cap_unit_conflict']+=1;continue
        if not {name_key(r['official_issuer']),name_key(r['instrument_name'])}&({name_key(q.get('longName')),name_key(q.get('shortName'))}-{''}):rejections['issuer_name_unreconciled']+=1;continue
        if r['issuer'] in existing_issuers and ticker not in known:rejections['issuer_already_in_canonical']+=1;continue
        row=dict(r);row['source_quote']={'ticker':ticker,'exchange':r['exchange'],'currency':curr,'quote_type':'EQUITY','name':q.get('longName') or q.get('shortName'),'observed_cap':cap,'observed_price':price,'observed_shares':shares,'observed_cap_usd':cap*rate,'cap_currency':curr,'cap_unit_ratio':ratio,'usd_per_native':rate,'fx_reference_date':fx['reference_date'],'fx_source':FX_URL};matches[r['issuer']].append(row)
    result=[]
    for group in matches.values():
        if len({r['exchange'] for r in group})!=1:rejections['ambiguous_primary_venue']+=1;continue
        group.sort(key=lambda r:(isinstance(r['reported_turnover'],(int,float)) and r['reported_turnover'] or 0,r['ticker']),reverse=True)
        result.append(group[0])
    return sorted(result,key=lambda r:r['ticker']),dict(rejections)

def collect(provider,now,canonical,download=fetch):
    try:
        fxraw=download(FX_URL,256_000);fx=parse_fx(fxraw,now);roster=[];proof=[]
        for typ,report in REPORTS.items():
            notice=download(report['notice'],512_000)
            if report['attachment'].encode() not in notice or report['month'].encode() not in notice:raise ValueError('official notice/report link mismatch')
            raw=download(report['attachment'],8_000_000);rows,counts=report_rows(raw,typ,report,now);roster.extend(rows);proof.append({'market':typ,'source_asof':report['asof'],'report_url':report['attachment'],'notice_url':report['notice'],'source_sha256':sha256(raw).hexdigest(),'notice_sha256':sha256(notice).hexdigest(),**counts})
        quotes=[];markets=[]
        for ex,(curr,_,_,region) in VENUES.items():
            q=screen(provider,region,ex,min(300e6,300e6/fx['usd_per_native'][curr]));quotes.extend(q);markets.append({'exchange':ex,'provider_rows':len(q)})
        rows,rejected=verified_matches(roster,quotes,fx,canonical)
        if not rows:raise ValueError('no verified Nordic source rows')
        return {'policy':POLICY,'scope':'research_only','status':'observed','observed_at':now.isoformat(),'source':STATS,'reports':proof,'markets':markets,'fx':fx,'fx_sha256':sha256(fxraw).hexdigest(),'rejections':rejected,'rows':rows}
    except Exception as exc:return {'policy':POLICY,'scope':'research_only','status':'source_unavailable','observed_at':now.isoformat(),'reason':type(exc).__name__,'rows':[]}
