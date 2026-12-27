"""Both breakout universes use a single exact listing-identity registry."""
from datetime import date
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

from scripts.equity_fund_identity import exclude_verified_funds, verified_fund_identity, exclude_verified_warrants
from research.prebreakout.smallcap_ohlcv_collector import cohort
from scripts.refresh_prebreakout_scanner import eligible_universe_tickers, candidates


class EquityFundIdentityTests(unittest.TestCase):
    def setUp(self):
        self.as_of=date(2026,12,12)
        self.rows=[
            {"ticker":"IFN","name":"India Fund, Inc. (The)","quote_type":"EQUITY","market_cap":493_725_152},
            {"ticker":"HQL","name":"TeklaLife Sciences Investors","quote_type":"EQUITY","market_cap":524_842_912},
            {"ticker":"ASGI","name":"abrdn Global Infrastructure Inc","quote_type":"EQUITY","market_cap":615_028_480},
            {"ticker":"AAPL","name":"Apple Inc.","quote_type":"EQUITY","market_cap":3e12},
            {"ticker":"FUND","name":"Fund Services Corporation","quote_type":"EQUITY","market_cap":900e6},
        ]

    def test_exact_funds_do_not_consume_slots_in_either_collector(self):
        filtered,removed=exclude_verified_funds(self.rows,self.as_of)
        self.assertEqual(set(removed),{"IFN","HQL","ASGI"})
        self.assertTrue(all(source.startswith("https://www.sec.gov/") for source in removed.values()))
        self.assertEqual(eligible_universe_tickers(filtered),{"AAPL","FUND"})
        self.assertEqual(set(candidates(filtered,self.as_of)),{"AAPL","FUND"})
        self.assertEqual(cohort(self.rows,as_of=self.as_of),["FUND"])
        self.assertEqual(len(self.rows),5)

    def test_latest_watch_funds_match_exact_reviewed_names_in_both_collectors(self):
        names={"ACP":"Aberdeen Income Credit Strategi","CPZ":"Calamos Long/Short Equity & Dyn","DHF":"Dreyfus High Yield Strategies F",
               "EIC":"Eagle Point Income Company Inc.","FPF":"First Trust Intermediate Durati"}
        rows=[{"ticker":ticker,"name":name,"quote_type":"EQUITY","market_cap":500e6}
              for ticker,name in names.items()]
        filtered,removed=exclude_verified_funds(rows,self.as_of)
        self.assertEqual(filtered,[])
        self.assertEqual(set(removed),set(names))
        self.assertEqual(cohort(rows,as_of=self.as_of),[])
        for row in rows:
            ticker=row["ticker"]
            self.assertFalse(verified_fund_identity(ticker,row,date(2026,12,11)))
            self.assertFalse(verified_fund_identity(ticker,row,date(2027,3,10)))
            changed={**row,"name":row["name"]+" Other Issuer"}
            self.assertFalse(verified_fund_identity(ticker,changed,self.as_of))
            self.assertEqual(cohort([changed],as_of=self.as_of),[ticker])

    def test_dec24_actual_daily_funds_and_preferred_class(self):
        rows=[
            {'ticker': 'AVK', 'name': 'Advent Claymore Convertible Sec', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'Advent Convertible and Income Fund is a closed-ended fixed income mutual fund launched and managed by…', 'market_cap': 437514048.0},
            {'ticker': 'BTT', 'name': 'BlackRock Municipal 2030 Target', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'Blackrock Municipal 2030 Target Term Trust is a closed end fixed income mutual fund launched by…', 'market_cap': 1376853888.0},
            {'ticker': 'FFA', 'name': 'First Trust Enhanced Equity Inc', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'First Trust Enhanced Equity Income Fund is a closed-ended equity mutual fund launched and managed by…', 'market_cap': 416151936.0},
            {'ticker': 'GUT', 'name': 'The Gabelli Utility Trust', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'The Gabelli Utility Trust is a closed-ended equity mutual fund launched by GAMCO Investors, Inc.', 'market_cap': 452626272.0},
            {'ticker': 'IGD', 'name': 'Voya Global Equity Dividend and', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'Voya Global Equity Dividend and Premium Opportunity Fund is a closed-ended equity mutual fund…', 'market_cap': 483277600.0},
            {'ticker': 'NFJ', 'name': 'AllianzGI NFJ Dividend, Interes', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'Virtus Dividend, Interest & Premium Strategy Fund is a closed ended equity mutual fund launched and…', 'market_cap': 922467456.0},
            {'ticker': 'PDT', 'name': 'John Hancock Premium Dividend F', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'John Hancock Premium Dividend Fund is a closed ended equity mutual fund launched and managed by John…', 'market_cap': 565630080.0},
            {'ticker': 'TY', 'name': 'Tri Continental Corporation', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'Tri-Continental Corporation is a closed ended equity mutual fund launched and managed by Columbia…', 'market_cap': 1611757568.0},
            {'ticker': 'TYG', 'name': 'Tortoise Energy Infrastructure Corporation', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'Tortoise Energy Infrastructure Corporation is a closed ended equity mutual fund launched and managed…', 'market_cap': 916939968.0},
            {'ticker': 'VCV', 'name': 'Invesco California Value Munici', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'Invesco California Value Municipal Income Trust is a closed-ended fixed income mutual fund launched…', 'market_cap': 464166912.0},
            {'ticker': 'VGM', 'name': 'Invesco Trust for Investment Gr', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'Invesco Trust for Investment Grade Municipals is a closed-ended fixed income mutual fund launched by…', 'market_cap': 467196352.0},
            {'ticker': 'VKQ', 'name': 'Invesco Municipal Trust', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'Invesco Municipal Trust is a closed-ended fixed income mutual fund launched by Invesco Ltd.', 'market_cap': 460599232.0},
            {'ticker': 'VMO', 'name': 'Invesco Municipal Opportunity Trust', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'Invesco Municipal Opportunity Trust is a closed ended fixed income mutual fund launched by Invesco Ltd.', 'market_cap': 558524992.0},
            {'ticker': 'WIW', 'name': 'Western Asset Inflation-Linked ', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'business_summary': 'Western Asset/Claymore Inflation-Linked Opportunities & Income Fund is a closed-ended fixed income…', 'market_cap': 471117824.0},
        ]
        now=date(2026,12,24)
        common={"ticker":"WFC","name":"Wells Fargo & Company","quote_type":"EQUITY","market_cap":500e6,"region":"United States","currency":"USD"}
        preferred={**common,"ticker":"WFC-PC","name":"Wells Fargo & Company Depositar","quote_type":"PREFERRED"}
        # Both roster enumerators remove the explicit preferred class; the
        # exact company common share remains eligible regardless of issuer name.
        self.assertEqual(eligible_universe_tickers([common,preferred]),{"WFC"})
        self.assertEqual(set(candidates([common,preferred],now)),{"WFC"})
        self.assertEqual(cohort([common,preferred],as_of=now),["WFC"])
        filtered,removed=exclude_verified_funds([*rows,common,preferred],now)
        self.assertEqual(set(removed),{r["ticker"] for r in rows})
        self.assertEqual(eligible_universe_tickers(filtered),{"WFC"})
        self.assertEqual(set(candidates(filtered,now)),{"WFC"})
        self.assertEqual(cohort([*rows,common,preferred],as_of=now),["WFC"])
        self.assertEqual(exclude_verified_funds(rows,date(2026,12,23))[1],{})
        self.assertEqual(exclude_verified_funds(rows,date(2027,3,10))[1],{})
        for row in rows:
            self.assertTrue(verified_fund_identity(row["ticker"],{**row,"exchange":"NYQ"},now))
            for change in ({"name":"Other issuer"},{"business_summary":"Other issuer"},{"exchange":"XNAS"},
                           {"currency":"CAD"},{"quote_type":"PREFERRED"},{"region":"Canada"}):
                other={**row,**change}
                self.assertFalse(verified_fund_identity(row["ticker"],other,now))
                self.assertEqual(exclude_verified_funds([row,other],now)[1],{})

    def test_dec13_cef_batch_is_exact_prospective_and_usd_listed(self):
        names={"AOD":"Aberdeen Total Dynamic Dividend","BGB":"Blackstone / GSO Strategic Cred",
               "BGR":"BlackRock Energy and Resources ","BGY":"Blackrock Enhanced Internationa",
               "BLW":"Blackrock Limited Duration Inco","BMEZ":"BlackRock Health Sciences Trust",
               "ETB":"Eaton Vance Tax-Managed Buy-Wri","ETJ":"Eaton Vance Risk-Managed Divers",
               "ETO":"Eaton Vance Tax-Advantage Globa","ETW":"Eaton Vance Corporation Eaton V",
               "FSCO":"FS Credit Opportunities Corp.","GGT":"Gabelli Multi-Media Trust, Inc.",
               "NIE":"AllianzGI Equity & Convertible ","OXLC":"Oxford Lane Capital Corp.",
               "RCS":"PIMCO Strategic Income Fund, In","VVR":"Invesco Senior Income Trust  (D"}
        now=date(2026,12,13)
        rows=[{"ticker":ticker,"name":name,"quote_type":"EQUITY","market_cap":500e6,
               "region":"United States","currency":"USD"} for ticker,name in names.items()]
        ambiguous={**rows[0],"ticker":"FTF","name":"52385"}
        self.assertEqual(cohort([*rows,ambiguous],as_of=now),["FTF"])
        self.assertEqual(set(exclude_verified_funds(rows,now)[1]),set(names))
        self.assertEqual(set(cohort(rows,as_of=self.as_of)),set(names))
        self.assertEqual(set(cohort(rows,as_of=date(2027,3,10))),set(names))
        for row in rows:
            for change in ({"name":"Another issuer"},{"region":"Canada"},{"currency":"CAD"}):
                other={**row,**change}
                self.assertFalse(verified_fund_identity(row["ticker"],other,now))
                self.assertEqual(exclude_verified_funds([row,other],now)[1],{})

    def test_numeric_display_names_need_exact_issuer_description(self):
        rows=[
            ("DHY","146692","UBS Asset Management High Yield Credit Fund is a closed ended fixed income mutual fund launched and…",
             "UBS Asset Management High Yield Credit Fund is a closed ended fixed income mutual fund launched and managed by Credit Suisse Asset Management, LLC."),
            ("FTF","52385","Franklin Limited Duration Income Trust is a closed-ended fixed income mutual fund launched by…",
             "Franklin Limited Duration Income Trust is a closed-ended fixed income mutual fund launched by Franklin Resources, Inc."),
        ]
        for ticker,name,compact,full in rows:
            row={"ticker":ticker,"name":name,"quote_type":"EQUITY","market_cap":200e6,
                 "region":"United States","currency":"USD"}
            now=date(2026,12,13)
            for summary in (compact,full):
                candidate={**row,"business_summary":summary}
                self.assertEqual(cohort([candidate],as_of=now),[])
                self.assertIn(ticker,exclude_verified_funds([candidate],now)[1])
                self.assertEqual(exclude_verified_funds([candidate,row],now)[1],{})
                self.assertEqual(cohort([candidate],as_of=self.as_of),[ticker])
            for summary in (None,"Another issuer is a closed-ended fixed income mutual fund"):
                self.assertEqual(cohort([{**row,"business_summary":summary}],as_of=now),[ticker])

    def test_issuer_class_keeps_common_shares_and_reits(self):
        base={"quote_type":"EQUITY","market_cap":500e6,"region":"United States","currency":"USD"}
        warrant={**base,"ticker":"DJTWW","name":"Trump Media & Technology Group "}
        common={**warrant,"ticker":"DJT"}
        reit={**base,"ticker":"ORC","name":"Orchid Island Capital, Inc."}
        dmb={**base,"ticker":"DMB","name":"Dreyfus Municipal Bond Infrastr",
             "business_summary":"BNY Mellon Municipal Bond Infrastructure Fund, Inc."}
        dpg={**base,"ticker":"DPG","name":"Duff & Phelps Global Utility In",
             "business_summary":"Duff & Phelps Utility and Infrastructure Fund Inc."}
        now=date(2026,12,13)
        self.assertEqual(cohort([dmb,dpg,warrant,common,reit],as_of=now),["DJT","ORC"])
        self.assertEqual(set(exclude_verified_funds([dmb,dpg,warrant,common,reit],now)[1]),
                         {"DMB","DPG"})
        self.assertFalse(verified_fund_identity("DJTWW",warrant,now))
        filtered,removed=exclude_verified_warrants([warrant,common,reit],now)
        self.assertEqual(eligible_universe_tickers(filtered),{"DJT","ORC"})
        self.assertEqual(set(removed),{"DJTWW"})
        self.assertEqual(exclude_verified_warrants([warrant,{**warrant,"name":"Unrelated Issuer"}],now)[1],{})
        self.assertEqual(exclude_verified_warrants([warrant],self.as_of)[1],{})
        self.assertEqual(exclude_verified_warrants([warrant],date(2027,3,10))[1],{})
        self.assertEqual(cohort([{**warrant,"name":"Unrelated Issuer"}],as_of=now),["DJTWW"])
        self.assertEqual(cohort([warrant],as_of=self.as_of),["DJTWW"])
        self.assertEqual(cohort([warrant],as_of=date(2027,3,10)),["DJTWW"])
        for row in (dmb,dpg):
            unknown={**row,"business_summary":"Another issuer"}
            self.assertEqual(cohort([unknown],as_of=now),[row["ticker"]])
            self.assertEqual(exclude_verified_funds([row,unknown],now)[1],{})

    def test_dec14_exact_funds_preserve_companies_and_ambiguous_names(self):
        rows=[
            {'ticker': 'BGT', 'name': 'BlackRock Floating Rate Income ', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 284527840.0, 'business_summary': 'BlackRock Floating Rate Income Trust is a close ended fixed income mutual fund launched by BlackRoack…'},
            {'ticker': 'BKT', 'name': 'BlackRock Income Trust Inc. (Th', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 308018944.0, 'business_summary': 'BlackRock Income Trust, Inc.'},
            {'ticker': 'BRW', 'name': '187480', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 276734400.0, 'business_summary': 'Saba Capital Income & Opportunities Fund is a closed-ended balanced mutual fund launched by Voya…'},
            {'ticker': 'BSTZ', 'name': 'BlackRock Science and Technolog', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 1629236480.0, 'business_summary': 'BlackRock Science and Technology Term Trust is a closed-ended equity mutual fund launched by…'},
            {'ticker': 'SPPP', 'name': '"Sprott Physical Platinum and P', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 417864640.0, 'business_summary': None},
            {'ticker': 'SRV', 'name': 'Cushing MLP & Infrastructure To', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 198876560.0, 'business_summary': 'NXG Cushing Midstream Energy Fund is a closed-ended balanced mutual fund launched by Swank Capital, LLC.'},
            {'ticker': 'TDF', 'name': 'Templeton Dragon Fund, Inc.', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 220415184.0, 'business_summary': None},
            {'ticker': 'THW', 'name': 'Tekla World Healthcare Fund Sha', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 497061344.0, 'business_summary': 'Abrdn World Healthcare Fund is a closed-ended balanced mutual fund launched and managed by abrdn Inc.'},
            {'ticker': 'BANX', 'name': 'StoneCastle Financial Corp', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 176823936.0, 'business_summary': 'ArrowMark Financial Corp.'},
            {'ticker': 'BIT', 'name': 'BlackRock Multi-Sector Income T', 'region': 'United States', 'currency': 'USD', 'quote_type': 'EQUITY', 'market_cap': 617418496.0, 'business_summary': 'BlackRock Multi-Sector Income Trust is a close ended fixed income mutual fund launched by BlackRock, Inc.'},
        ]
        now=date(2026,12,15)
        controls=[{**rows[0],"ticker":t,"name":t+" Company"} for t in ("LAW","CTNM")]
        self.assertEqual(cohort([*rows,*controls],as_of=now),["CTNM","LAW"])
        self.assertEqual(len(exclude_verified_funds(rows,now)[1]),10)
        self.assertEqual(len(cohort(rows,as_of=date(2026,12,14))),10)
        for ticker in ("BANX","BRW","SRV","THW"):
            row=next(row for row in rows if row["ticker"]==ticker)
            mismatched={**row,"business_summary":"Unknown issuer"}
            self.assertFalse(verified_fund_identity(ticker,mismatched,now))
            self.assertEqual(exclude_verified_funds([row,mismatched],now)[1],{})

    def test_dec17_closed_end_listing_exclusion_is_exact_and_prospective(self):
        names = {
            "MPV": "Barings Participation Investors",
            "MUA": "BlackRock MuniAssets Fund, Inc.",
            "NBB": "Nuveen Taxable Municipal Income Fund",
            "NDMO": "Nuveen Dynamic Municipal Opportunities Fund",
        }
        now = date(2026, 12, 17)
        rows = [dict(ticker=t, name=n, region="United States", currency="USD",
                     quote_type="EQUITY", market_cap=200e6) for t, n in names.items()]
        self.assertEqual(cohort(rows, as_of=now), [])
        self.assertEqual(set(exclude_verified_funds(rows, now)[1]), set(names))
        self.assertEqual(cohort(rows, as_of=date(2026, 12, 16)), sorted(names))
        for row in rows:
            for field, value in (("name", "Unrelated issuer"), ("currency", "CAD"),
                                 ("region", "Canada"), ("quote_type", "ETF")):
                variant = {**row, field: value}
                self.assertEqual(exclude_verified_funds([row, variant], now)[1], {})

    def test_dec21_closed_end_funds_need_exact_issuer_and_venue_in_both_paths(self):
        names = [
            ("EOI", "Eaton Vance Enhance Equity Inco", "Eaton Vance Enhanced Equity Income Fund is a closed ended equity mutual fund launched and managed by…", "XNYS"),
            ("ETG", "Eaton Vance Tax-Advantaged Glob", "Eaton Vance Tax-Advantaged Global Dividend Income Fund is a closed ended equity mutual fund launched…", "XNYS"),
            ("ETV", "Eaton Vance Corporation Eaton V", "Eaton Vance Tax-Managed Buy-Write Opportunities Fund is a closed-ended equity mutual fund launched…", "XNYS"),
            ("EVN", "Eaton Vance Municipal Income Tr", "Eaton Vance Municipal Income Trust is a close ended fixed income mutual fund launched and managed by…", "XNYS"),
            ("EIM", "100401", "Eaton Vance Municipal Bond Fund is a closed ended fixed income mutual fund launched and managed by…", "XASE"),
            ("EOS", "Eaton Vance Enhance Equity Inco", "Eaton Vance Enhanced Equity Income Fund II is a closed-ended equity mutual fund launched and managed…", "XNYS"),
            ("ETX", "Eaton Vance Municipal Income 20", "Eaton Vance Municipal Income 2028 Term Trust is a closed ended fixed income mutual fund launched and…", "XNYS"),
            ("OPP", "RiverNorth/DoubleLine Strategic", "RiverNorth/DoubleLine Strategic Opportunity Fund, Inc.", "XNYS"),
        ]
        now=date(2026,12,21)
        rows=[dict(ticker=t,name=n,business_summary=s,region="United States",
                   currency="USD",quote_type="EQUITY",market_cap=500e6)
              for t,n,s,_ in names]
        tickers={x["ticker"] for x in rows}
        untouched=[{**rows[0],"ticker":"OSG","name":"Overseas Shipholding Group"}]
        filtered,removed=exclude_verified_funds([*rows,*untouched],now)
        self.assertEqual(set(removed),tickers)
        self.assertEqual(eligible_universe_tickers(filtered),{"OSG"})
        self.assertEqual(candidates(filtered,now),["OSG"])
        self.assertEqual(cohort([*rows,*untouched],as_of=now),["OSG"])
        self.assertEqual(set(cohort(rows,as_of=date(2026,12,20))),tickers)
        for row,(_,_,_,venue) in zip(rows,names):
            ticker=row["ticker"]
            self.assertTrue(verified_fund_identity(ticker,{**row,"venue":venue},now))
            for variant in ({"name":"Different issuer"},{"business_summary":"Different issuer"},
                            {"currency":"CAD"},{"quote_type":"PREFERRED"},
                            {"venue":"XASE" if venue=="XNYS" else "XNYS"}):
                other={**row,**variant}
                self.assertFalse(verified_fund_identity(ticker,other,now))
                self.assertEqual(exclude_verified_funds([row,other],now)[1],{})

    def test_dec23_exact_venue_and_provider_aliases_exclude_twelve_funds(self):
        names=[
            ("EVV","316100","Eaton Vance Limited Duration Income Fund is a closed-ended fixed income mutual fund launched and…","XASE"),
            ("MUJ","Blackrock MuniHoldings New Jers","BlackRock MuniHoldings New Jersey Quality Fund, Inc.","XNYS"),
            ("PDX","170604",None,"XNYS"),
            ("PTA","240905","Cohen & Steers Tax-Advantaged Preferred Securities and Income Fund is a close-end fixed income mutual…","XNYS"),
            ("RMT","Royce Micro-Cap Trust, Inc.",None,"XNYS"),
            ("GUG","Guggenheim Active Allocation Fund",None,"XNYS"),
            ("IIM","Invesco Value Municipal Income ","Invesco Value Municipal Income Trust is a closed-ended fixed income mutual fund launched by Invesco Ltd.","XNYS"),
            ("IQI","Invesco Quality Municipal Income Trust","Invesco Quality Municipal Income Trust is a closed-ended fixed income mutual fund launched by Invesco…","XNYS"),
            ("NKX","Nuveen California AMT-Free Qual","Nuveen California AMT-Free Quality Municipal Income Fund is a closed ended fixed income mutual fund…","XNYS"),
            ("NMCO","Nuveen Municipal Credit Opportunities Fund",None,"XNYS"),
            ("PFN","PIMCO Income Strategy Fund II","PIMCO Income Strategy Fund II is a closed-ended fixed income mutual fund launched and managed by…","XNYS"),
            ("WDI","Western Asset Diversified Income Fund",None,"XNYS"),
        ]
        now=date(2026,12,23)
        rows=[dict(ticker=t,name=n,business_summary=s,region="United States",currency="USD",quote_type="EQUITY",market_cap=500e6) for t,n,s,_ in names]
        expected={r["ticker"] for r in rows}
        self.assertEqual(set(exclude_verified_funds(rows,now)[1]),expected)
        self.assertEqual(cohort(rows,as_of=now),[])
        self.assertEqual(set(cohort(rows,as_of=date(2026,12,22))),expected)
        self.assertEqual(set(cohort(rows,as_of=date(2027,3,10))),expected)
        for row,(_,_,_,venue) in zip(rows,names):
            self.assertTrue(verified_fund_identity(row["ticker"],{**row,"venue":venue},now))
            for change in ({"name":"Different issuer"},{"business_summary":"Different issuer"},{"currency":"CAD"},{"region":"Canada"},{"quote_type":"PREFERRED"},{"venue":"XNYS" if venue=="XASE" else "XASE"}):
                other={**row,**change}
                self.assertFalse(verified_fund_identity(row["ticker"],other,now))
                self.assertEqual(exclude_verified_funds([row,other],now)[1],{})
        # Numeric labels alone are not generic fund heuristics.
        self.assertFalse(verified_fund_identity("UNRELATED",{**rows[2],"ticker":"UNRELATED"},now))

    def test_dec22_lse_funds_exact_pence_listing_not_reit_or_other_share_class(self):
        names=[
            ("ALW.L","ALLIANCE WITAN PLC ORD 2.5P",None,"GB00B11V7W98"),
            ("FCIT.L","F&C INVESTMENT TRUST PLC ORD 6.",None,"GB00BS88V647"),
            ("JMGI.L","JPMORGAN EMERGING MARKETS GROWT",None,"GB00BMXWN182"),
            ("PCT.L","POLAR CAPITAL TECHNOLOGY TRUST ",None,"GB00BR3YV268"),
            ("PSH.L","PERSHING SQUARE HOLDINGS LTD OR","Pershing Square Holdings, Ltd.","GG00BPFJTF46"),
            ("SMT.L","SCOTTISH MORTGAGE INVESTMENT TR",None,"GB00BLDYK618"),
        ]
        now=date(2026,12,22)
        rows=[dict(ticker=t,name=n,business_summary=s,region="United Kingdom",
                   currency="GBp",quote_type="EQUITY",market_cap=500e6)
              for t,n,s,_ in names]
        controls=[{**rows[0],"ticker":t,"name":n} for t,n in (
            ("BBOX.L","TRITAX BIG BOX REIT PLC ORD 1P"),
            ("III.L","3I GROUP PLC ORD 73 19/22P"),
            ("ICG.L","ICG PLC ORD 26 1/4P"),
            ("PSHD.L","PERSHING SQUARE HOLDINGS LTD OR"))]
        filtered,removed=exclude_verified_funds([*rows,*controls],now)
        self.assertEqual(set(removed),{x["ticker"] for x in rows})
        self.assertEqual(eligible_universe_tickers(filtered),{x["ticker"] for x in controls})
        self.assertEqual(set(cohort([*rows,*controls],as_of=now)),{x["ticker"] for x in controls})
        self.assertEqual(set(cohort(rows,as_of=date(2026,12,21))),{x["ticker"] for x in rows})
        self.assertEqual(exclude_verified_funds(rows,date(2027,3,10))[1],{})
        for row,(_,_,_,isin) in zip(rows,names):
            ticker=row["ticker"]
            self.assertTrue(verified_fund_identity(ticker,{**row,"venue":"XLON","isin":isin},now))
            for variant in ({"name":"Different issuer"},{"business_summary":"Different issuer"},
                            {"currency":"GBP"},{"currency":"USD"},{"quote_type":"PREFERRED"},
                            {"region":"United States"},{"venue":"XNYS"},{"isin":"GB0000000000"}):
                other={**row,**variant}
                self.assertFalse(verified_fund_identity(ticker,other,now))
                self.assertEqual(exclude_verified_funds([row,other],now)[1],{})

    def test_dec27_new_canonical_funds_are_excluded_only_prospectively(self):
        names=[
            ("BCAT","BlackRock Capital Allocation Term Trust",None),
            ("BDJ","Blackrock Enhanced Equity Divid","BlackRock Enhanced Equity Dividend Trust is a closed-ended equity mutual fund launched by BlackRock, Inc."),
            ("BPRE","Bluerock Private Real Estate Fund",None),
            ("BTX","BlackRock Technology and Privat","BlackRock Technology and Private Equity Term Trust is a mutual fund launched by BlackRock, Inc."),
        ]
        rows=[dict(ticker=t,name=n,business_summary=s,region="United States",
                   currency="USD",quote_type="EQUITY",market_cap=500e6) for t,n,s in names]
        now=date(2026,12,28)
        controls=[{**rows[0],"ticker":"BUR","name":"Burford Capital Limited"},
                  {**rows[0],"ticker":"BGIN","name":"Bgin Blockchain Limited"}]
        filtered,removed=exclude_verified_funds([*rows,*controls],now)
        self.assertEqual(set(removed),{r["ticker"] for r in rows})
        self.assertEqual(eligible_universe_tickers(filtered),{"BUR","BGIN"})
        self.assertEqual(set(candidates(filtered,now)),{"BUR","BGIN"})
        self.assertEqual(set(cohort([*rows,*controls],as_of=now)),{"BUR","BGIN"})
        self.assertEqual(exclude_verified_funds(rows,date(2026,12,27))[1],{})
        self.assertEqual(exclude_verified_funds(rows,date(2027,3,10))[1],{})
        for row in rows:
            ticker=row["ticker"]
            self.assertTrue(verified_fund_identity(ticker,{**row,"exchange":"NYQ"},now))
            for variant in ({"name":"Different issuer"},{"business_summary":"Different summary"},
                            {"currency":"CAD"},{"quote_type":"ETF"},{"region":"Canada"},
                            {"exchange":"NMS"}):
                other={**row,**variant}
                self.assertFalse(verified_fund_identity(ticker,other,now))
                self.assertEqual(exclude_verified_funds([row,other],now)[1],{})

    def test_name_conflict_and_registry_expiry_cannot_exclude_operating_company(self):
        different={"ticker":"IFN","name":"Other Issuer","quote_type":"EQUITY","market_cap":500e6}
        filtered,removed=exclude_verified_funds([self.rows[0],different],self.as_of)
        self.assertEqual(filtered,[self.rows[0],different])
        self.assertEqual(removed,{})
        self.assertFalse(verified_fund_identity("IFN",different,self.as_of))
        self.assertFalse(verified_fund_identity("IFN",self.rows[0],date(2027,3,10)))
        self.assertFalse(verified_fund_identity("IFN",self.rows[0],date(2026,12,11)))


if __name__=="__main__":
    unittest.main()
