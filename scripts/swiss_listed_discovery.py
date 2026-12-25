"""Research-only exact Swiss primary common-equity discovery from SIX."""
from collections import Counter,defaultdict
from datetime import date
from hashlib import sha256
import json,math,re,xml.etree.ElementTree as ET
from urllib.request import Request,urlopen
from uk_canada_listed_discovery import screen,_valid_isin

POLICY='swiss_primary_equity_discovery_v1'
SOURCE='https://www.six-group.com/sheldon/equity_issuers/v1/equity_issuers.json'
FX_URL='https://www.nationalbanken.dk/api/currencyratesxml?lang=en'

def fetch(url,limit):
    with urlopen(Request(url,headers={'User-Agent':'Vestra public listed-security identity','Accept':'application/json, application/xml, text/xml, */*'}),timeout=30) as resp:raw=resp.read(limit+1)
    if not 0<len(raw)<=limit:raise ValueError('invalid official source size')
    return raw

def name_key(v):return ''.join(c for c in v.casefold() if c.isalnum()) if isinstance(v,str) else ''

def parse_source(raw,now):
    data=json.loads(raw);rows=data.get('itemList')
    if (data.get('status')!='Ok' or not isinstance(rows,list) or type(data.get('totalCount')) is not int
        or data['totalCount']!=len(rows) or not 100<=len(rows)<=1000):raise ValueError('incomplete SIX issuer roster')
    valid=[];all_active=[];counts=Counter();today=int(now.strftime('%Y%m%d'))
    for r in rows:
        if not isinstance(r,dict):raise ValueError('invalid SIX issuer row')
        if (r.get('primaryListing') is not True or r.get('country')!='CH' or r.get('tradingCurrency')!='CHF'
            or r.get('tradingPlatform')!='XSWX' or r.get('lastListingDate')!=99991231
            or type(r.get('firstListingDate')) is not int or not 19000101<=r['firstListingDate']<=today):continue
        symbol=r.get('valorSymbol');name=r.get('company');isin=r.get('isin')
        if not isinstance(symbol,str) or not re.fullmatch(r'[A-Z0-9]+',symbol) or not name_key(name) or not _valid_isin(isin):continue
        row={'ticker':symbol+'.SW','official_issuer':name,'isin':isin,'exchange':'EBS','currency':'CHF','country':'CH','official_venue':'XSWX','primary_listing':True,'share_class':r.get('classOfShareCode'),'regulatory_standard':r.get('regulatoryStandard'),'first_listing_date':r['firstListingDate'],'last_listing_date':r['lastListingDate']}
        all_active.append(row);counts['domestic_primary_active_identity']+=1
        if r.get('classOfShareCode') not in ('RS','BS') or r.get('regulatoryStandard') in ('Standard for Investment Companies','Standard for Depository Receipts') or not isinstance(r.get('regulatoryStandard'),str):continue
        valid.append(row);counts['ordinary_share_class']+=1
    if len(valid)<100:raise ValueError('incomplete verified Swiss primary equity roster')
    return valid,all_active,dict(counts)

def parse_fx(raw,now):
    root=ET.fromstring(raw);days=root.findall('dailyrates')
    if root.tag!='exchangerates' or root.get('author')!='Danmarks Nationalbank' or root.get('refcur')!='DKK' or len(days)!=1:raise ValueError('unexpected FX source')
    day=days[0];stamp=date.fromisoformat(day.attrib['id'])
    if not 0<=(now.date()-stamp).days<=7:raise ValueError('stale FX')
    rates={}
    for r in day.findall('currency'):
        code=r.attrib['code'];value=float(r.attrib['rate'])
        if code in rates or not math.isfinite(value) or value<=0:raise ValueError('bad FX observation')
        rates[code]=value
    if not {'CHF','USD'}<=rates.keys():raise ValueError('missing current FX currencies')
    return {'source':FX_URL,'reference_date':stamp.isoformat(),'dkk_per_100':{k:rates[k] for k in ('CHF','USD')},'usd_per_native':{'CHF':rates['CHF']/rates['USD']}}

def verified_matches(roster,all_active,quotes,fx,canonical):
    by=defaultdict(list);qby=defaultdict(list);groups=defaultdict(list);rejections=Counter();isin_counts=Counter(r['isin'] for r in roster)
    known={r['ticker'] for r in canonical['stocks']};existing_issuers={r['official_issuer'] for r in all_active if r['ticker'] in known}
    for r in roster:by[r['ticker']].append(r)
    for q in quotes:
        if isinstance(q,dict) and isinstance(q.get('symbol'),str):qby[q['symbol']].append(q)
    rate=fx['usd_per_native']['CHF']
    for ticker,rs in by.items():
        if len(rs)!=1 or len(qby.get(ticker,[]))!=1 or isin_counts[rs[0]['isin']]!=1:rejections['ambiguous_or_unobserved']+=1;continue
        r=rs[0];q=qby[ticker][0]
        if (q.get('exchange'),q.get('currency'),q.get('quoteType'))!=('EBS','CHF','EQUITY'):rejections['current_identity_conflict']+=1;continue
        cap,price,shares=(q.get(k) for k in ('marketCap','regularMarketPrice','sharesOutstanding'))
        if not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in (cap,price,shares)):rejections['missing_cap_units']+=1;continue
        ratio=cap/(price*shares)
        if cap*rate<300_000_000 or not .9<=ratio<=1.1:rejections['below_usd_cap_or_conflicting_units']+=1;continue
        if name_key(r['official_issuer']) not in {name_key(q.get('longName')),name_key(q.get('shortName'))}:rejections['issuer_name_unreconciled']+=1;continue
        if r['official_issuer'] in existing_issuers and ticker not in known:rejections['issuer_already_in_canonical']+=1;continue
        row=dict(r);row['source_quote']={'ticker':ticker,'exchange':'EBS','currency':'CHF','quote_type':'EQUITY','name':q.get('longName') if name_key(q.get('longName'))==name_key(r['official_issuer']) else q.get('shortName'),'observed_cap':cap,'observed_price':price,'observed_shares':shares,'observed_cap_usd':cap*rate,'cap_currency':'CHF','cap_unit_ratio':ratio,'usd_per_native':rate,'fx_reference_date':fx['reference_date'],'fx_source':FX_URL};groups[r['official_issuer']].append(row)
    result=[]
    for rows in groups.values():
        if len(rows)!=1:rejections['ambiguous_multiple_verified_classes']+=1;continue
        result.append(rows[0])
    return sorted(result,key=lambda r:r['ticker']),dict(rejections)

def collect(provider,now,canonical,download=fetch):
    try:
        raw=download(SOURCE,2_000_000);roster,active,counts=parse_source(raw,now)
        fxraw=download(FX_URL,256_000);fx=parse_fx(fxraw,now)
        quotes=screen(provider,'ch','EBS',min(300e6,300e6/fx['usd_per_native']['CHF']))
        rows,rejected=verified_matches(roster,active,quotes,fx,canonical)
        if not rows:raise ValueError('no verified Swiss source observations')
        return {'policy':POLICY,'scope':'research_only','status':'observed','observed_at':now.isoformat(),'source':SOURCE,'source_sha256':sha256(raw).hexdigest(),'source_total':len(json.loads(raw)['itemList']),**counts,'provider_rows':len(quotes),'fx':fx,'fx_sha256':sha256(fxraw).hexdigest(),'rejections':rejected,'rows':rows}
    except Exception as exc:return {'policy':POLICY,'scope':'research_only','status':'source_unavailable','observed_at':now.isoformat(),'reason':type(exc).__name__,'rows':[]}
