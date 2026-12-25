"""Research scheduling preference: US S&P 500 proxy and verified Nasdaq listings."""
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import re,math
from urllib.request import Request,urlopen

POLICY='sp500_nasdaq_priority_research_v1'
SPY_SOURCE='https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-spy.xlsx'
NASDAQ_VENUES=frozenset(('NMS','NGM','NCM'))
US_SOURCE='us_listed_common_stock_discovery_v1'

def parse_spy(raw,now):
    """Physical SPY equity holdings are a dated proxy, not a licensed index roster."""
    import openpyxl
    book=openpyxl.load_workbook(BytesIO(raw),read_only=True,data_only=True)
    if book.sheetnames!=['holdings']:raise ValueError('unexpected SPY workbook')
    return parse_spy_rows(book.active.values,now,sha256(raw).hexdigest())

def parse_spy_rows(rows,now,source_sha256):
    rows=iter(rows)
    fund,ticker,stamp,_,header=(next(rows) for _ in range(5))
    if (fund[0]!='Fund Name:' or 'S&P 500' not in fund[1] or ticker[:2]!=('Ticker Symbol:','SPY')
        or stamp[0]!='Holdings:' or header[:8]!=('Name','Ticker','Identifier','SEDOL','Weight','Sector','Shares Held','Local Currency')):raise ValueError('incorrect SPY identity or schema')
    day=datetime.strptime(stamp[1],'As of %d-%b-%Y').date()
    if not 0<=(now.date()-day).days<=7:raise ValueError('stale or future SPY holdings')
    symbols=[]
    for r in rows:
        name,ticker,cusip,_,weight,_,shares,currency=r[:8]
        if (currency!='USD' or not isinstance(ticker,str) or not re.fullmatch(r'[A-Z][A-Z.\-]{0,8}',ticker)
            or not isinstance(name,str) or not name.strip()
            or not isinstance(cusip,str) or not re.fullmatch(r'[0-9A-Z]{9}',cusip)
            or not all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in (weight,shares))):continue
        symbols.append(ticker.replace('.','-'))
    if len(symbols)!=len(set(symbols)) or not 450<=len(symbols)<=550:raise ValueError('incomplete or ambiguous physical SPY holdings')
    return {'policy':'dated_physical_spy_holdings_proxy_v1','status':'observed','source':SPY_SOURCE,'as_of':day.isoformat(),'source_sha256':source_sha256,'tickers':sorted(symbols)}

def collect_spy(now):
    try:
        with urlopen(Request(SPY_SOURCE,headers={'User-Agent':'Vestra public listed-security research'}),timeout=30) as resp:raw=resp.read(2_000_001)
        if not 0<len(raw)<=2_000_000:raise ValueError('SPY response size')
        return parse_spy(raw,now)
    except Exception as exc:return {'policy':'dated_physical_spy_holdings_proxy_v1','status':'unavailable','source':SPY_SOURCE,'reason':type(exc).__name__}

def nasdaq_symbols(us_source):
    if us_source.get('policy')!=US_SOURCE or us_source.get('status','observed')!='observed':return set()
    out=set()
    for r in us_source.get('rows',[]):
        q=r.get('source_quote') or {};t=r.get('ticker')
        if (isinstance(t,str) and q.get('ticker')==t and r.get('exchange')==q.get('exchange')
            and q.get('exchange') in NASDAQ_VENUES and q.get('currency')=='USD' and q.get('quote_type')=='EQUITY'):
            out.add(t)
    return out

def priority_proof(spy,us_source,canonical_eligible,research_eligible):
    sp=set(spy.get('tickers',[])) if spy.get('status')=='observed' else None
    nq=nasdaq_symbols(us_source) if us_source.get('status','observed')=='observed' and us_source.get('policy')==US_SOURCE and bool(us_source.get('rows')) else None
    def audit(s):
        if s is None:return {'status':'unavailable'}
        return {'status':'observed','observed_count':len(s),'canonical_eligible':len(s&canonical_eligible),'additional_research':len(s&research_eligible),'uncovered':sorted(s-(canonical_eligible|research_eligible))}
    union=(sp or set())|(nq or set())
    return {'policy':POLICY,'scope':'research_order_only_no_scoring_or_eligibility_effect','spy':{**audit(sp),'source':SPY_SOURCE,'as_of':spy.get('as_of'),'source_sha256':spy.get('source_sha256')},
            'nasdaq':audit(nq),'priority_research_tickers':sorted(union&research_eligible),
            'union_observed':len(union) if sp is not None and nq is not None else None}

def partition_roster(eligible,priority):
    """Never drop or duplicate a name. All first-wave jobs finish before complement."""
    if type(eligible) is not set or not 1<=len(eligible)<=4000 or not set(priority)<=eligible:raise ValueError('invalid research roster')
    groups=[('priority',sorted(priority)),('complement',sorted(eligible-set(priority)))]
    result=[]
    for lane,symbols in groups:
        count=(len(symbols)+499)//500
        for i in range(count):result.append({'lane':lane,'tickers':symbols[i::count]})
    assert len({t for p in result for t in p['tickers']})==len(eligible)==sum(len(p['tickers']) for p in result)
    return result
