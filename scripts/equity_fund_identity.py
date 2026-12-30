"""Shared exact, reviewed fund identity for company-only scanner universes."""
from datetime import date
from functools import lru_cache
import json
from pathlib import Path
import re

# Review dated exact listings, not name heuristics. The provider can mark a
# closed-end fund's listed shares EQUITY even though it is not an operating
# issuer. Evidence is re-reviewable and deliberately expires; no live fetch.
FUND_IDENTITY_VERIFIED=date(2026,12,10)
FUND_IDENTITY_REVIEW_BY=date(2027,3,10)
ABERDEEN_LISTING_VERIFIED=date(2026,12,12)
WATCH_FUND_REVIEWED={"ACP","CPZ","DHF","EIC","FPF"}
ABERDEEN_LISTING_SOURCE=(
    "https://www.sec.gov/Archives/edgar/data/1635977/000110465926135177/tm2627282d9_ex99-xcx2.htm")
# Reviewed against the exact 2026-12-12 22:31 UTC canonical index.
# Numeric display names are not identity. Match both the exact reviewed
# compact/full issuer summary and the independently verified listing.
DEC13_CEF_REVIEWED=date(2026,12,13)
_BLACKROCK_CEF_REPORT=(
    "https://www.sec.gov/Archives/edgar/data/1320375/000119312526093621/d45858dncsr.htm")
_EATON_CEF_REPORT=(
    "https://www.eatonvance.com/resources/closed-end-fund-distribution-notices-19a.html")
_DEC13_EXACT_SUMMARIES={
    "DMB": ("BNY Mellon Municipal Bond Infrastructure Fund, Inc.",),
    "DPG": ("Duff & Phelps Utility and Infrastructure Fund Inc.",),
    "DHY": (
        "UBS Asset Management High Yield Credit Fund is a closed ended fixed income mutual fund launched and…",
        "UBS Asset Management High Yield Credit Fund is a closed ended fixed income mutual fund launched and managed by Credit Suisse Asset Management, LLC.",
    ),
    "FTF": (
        "Franklin Limited Duration Income Trust is a closed-ended fixed income mutual fund launched by…",
        "Franklin Limited Duration Income Trust is a closed-ended fixed income mutual fund launched by Franklin Resources, Inc.",
    ),
}
_DEC13_CEF_IDENTITIES={
    "AOD":("Aberdeen Total Dynamic Dividend",
           "https://www.aberdeeninvestments.com/en-us/investor/funds/view-all-funds/abrdn-total-dynamic-dividend-fund-us00326l1008"),
    "BGB":("Blackstone / GSO Strategic Cred",
           "https://www.blackstone.com/wp-content/uploads/sites/2/2023/01/fp0080961-1_blackstone-bgb_nportex_bannerless.pdf"),
    "BGR":("BlackRock Energy and Resources",_BLACKROCK_CEF_REPORT),
    "BGY":("Blackrock Enhanced Internationa",_BLACKROCK_CEF_REPORT),
    "BLW":("Blackrock Limited Duration Inco",
           "https://www.blackrock.com/us/individual/literature/press-release/11-20-2026-pr-2027-discount-management-program.pdf"),
    "BMEZ":("BlackRock Health Sciences Trust",_BLACKROCK_CEF_REPORT),
    "DHY":("146692",
           "https://www.sec.gov/Archives/edgar/data/1061353/000119312526167236/d215267d424b5.htm"),
    "DMB":("Dreyfus Municipal Bond Infrastr",
           "https://www.sec.gov/Archives/edgar/data/1565381/000094040026015912/primary_doc.xml"),
    "DPG":("Duff & Phelps Global Utility In",
           "https://www.sec.gov/Archives/edgar/data/1515671/000119312526292144/d132472dncsrs.htm"),
    "ETB":("Eaton Vance Tax-Managed Buy-Wri",_EATON_CEF_REPORT),
    "ETJ":("Eaton Vance Risk-Managed Divers",_EATON_CEF_REPORT),
    "ETO":("Eaton Vance Tax-Advantage Globa",_EATON_CEF_REPORT),
    "ETW":("Eaton Vance Corporation Eaton V",_EATON_CEF_REPORT),
    "FSCO":("FS Credit Opportunities Corp.",
            "https://www.sec.gov/Archives/edgar/data/1568194/000162828026058855/fsco63026n-csr.htm"),
    "FTF":("52385",
           "https://www.sec.gov/Archives/edgar/data/1233087/000119312526487228/d417895d8k.htm"),
    "GGT":("Gabelli Multi-Media Trust, Inc.",
           "https://www.sec.gov/Archives/edgar/data/921671/000182912626011976/ggt_n2.htm"),
    # CIK 1383441: exact former issuer name, unchanged listing ticker.
    "NIE":("AllianzGI Equity & Convertible",
           "https://www.sec.gov/Archives/edgar/data/1383441/000119312513455085/d634374d497.htm"),
    "OXLC":("Oxford Lane Capital Corp.",
            "https://www.sec.gov/Archives/edgar/data/1495222/000121390026028000/ea0281577-01_424b2.htm"),
    "RCS":("PIMCO Strategic Income Fund, In",
           "https://www.sec.gov/Archives/edgar/data/916183/000141036826091402/xslFormN-CEN_X01/primary_doc.xml"),
    "VVR":("Invesco Senior Income Trust  (D",
           "https://www.sec.gov/Archives/edgar/data/1059386/000105938626000021/xslFormN-CEN_X01/primary_doc.xml"),
}
# Reviewed against the Dec 14 canonical vintage; SPPP is a listed physical
# metals trust, not an operating company or a 1940 Act CEF.
DEC14_FUND_REVIEWED=date(2026,12,15)
_DEC14_FUND_IDENTITIES={
    'BANX':('StoneCastle Financial Corp',
        'https://www.sec.gov/Archives/edgar/data/1578987/000093041326003059/c117829_497ad.htm'),
    'BGT':('BlackRock Floating Rate Income',
        'https://www.blackrock.com/us/individual/education/closed-end-funds/2025-section-19-notices'),
    'BIT':('BlackRock Multi-Sector Income T',
        'https://www.blackrock.com/us/individual/education/closed-end-funds/2025-section-19-notices'),
    'BKT':('BlackRock Income Trust Inc. (Th',
        'https://www.blackrock.com/us/individual/education/closed-end-funds/2025-section-19-notices'),
    'BRW':('187480',
        'https://www.sec.gov/Archives/edgar/data/826020/000139834426011928/fp0099013-1_ncsrsixbrl.htm'),
    'BSTZ':('BlackRock Science and Technolog',
        'https://www.blackrock.com/us/individual/education/closed-end-funds/2025-section-19-notices'),
    'SPPP':('"Sprott Physical Platinum and P',
        'https://www.sec.gov/Archives/edgar/data/1539190/000199937126025120/ex99-1.htm'),
    'SRV':('Cushing MLP & Infrastructure To',
        'https://www.sec.gov/edgar/browse/?CIK=1400897'),
    'TDF':('Templeton Dragon Fund, Inc.',
        'https://www.sec.gov/Archives/edgar/data/919893/000119312526487244/d134853d8k.htm'),
    'THW':('Tekla World Healthcare Fund Sha',
        'https://www.sec.gov/Archives/edgar/data/1635977/000110465926062658/tm2532628d2_n2a.htm'),
}
_DEC14_EXACT_SUMMARIES={
    'BANX': ('ArrowMark Financial Corp.',),
    'BRW': ('Saba Capital Income & Opportunities Fund is a closed-ended balanced mutual fund launched by Voya…', 'Saba Capital Income & Opportunities Fund is a closed-ended balanced mutual fund launched by Voya Investment Management LLC.'),
    'SRV': ('NXG Cushing Midstream Energy Fund is a closed-ended balanced mutual fund launched by Swank Capital, LLC.',),
    'THW': ('Abrdn World Healthcare Fund is a closed-ended balanced mutual fund launched and managed by abrdn Inc.',),
}

# Independently checked sponsor identity and exact canonical listings on Dec 17.
DEC17_FUND_REVIEWED=date(2026,12,17)
_DEC17_FUND_IDENTITIES={
    "MPV":("Barings Participation Investors",
           "https://mpv.barings.com/press-releases/detail/59/barings-participation-investors-announces-quarterly-cash-dividend-of-0-37-per-share"),
    "MUA":("BlackRock MuniAssets Fund, Inc.",
           "https://www.blackrock.com/us/individual/products/240224/muniassets-fund"),
    "NBB":("Nuveen Taxable Municipal Income Fund",
           "https://documents.nuveen.com/Documents/Nuveen/Viewer.aspx?uniqueId=d9403dbd-14e7-42d9-95ae-6885975f044c"),
    "NDMO":("Nuveen Dynamic Municipal Opportunities Fund",
            "https://documents.nuveen.com/Documents/Nuveen/Viewer.aspx?uniqueId=d9403dbd-14e7-42d9-95ae-6885975f044c"),
}
# Exact index display-name + issuer description from the SHA-256 2e6b24cd… snapshot.
# Nasdaq Trader otherlisted.txt independently lists the same named fund shares:
# EIM is NYSE American (A); the other seven are NYSE (N). The canonical
# index has no venue field; an explicit future contradictory venue fails closed.
_DEC21_CEF_REVIEWED=date(2026,12,21)
_DEC21_CEF_IDENTITIES={
    "EOI": ("Eaton Vance Enhance Equity Inco", "Eaton Vance Enhanced Equity Income Fund is a closed ended equity mutual fund launched and managed by…", "XNYS", "https://www.sec.gov/Archives/edgar/data/1300391/000094039420001524/noncontestedfinal.htm"),
    "ETG": ("Eaton Vance Tax-Advantaged Glob", "Eaton Vance Tax-Advantaged Global Dividend Income Fund is a closed ended equity mutual fund launched…", "XNYS", "https://www.sec.gov/Archives/edgar/data/1300391/000094039420001524/noncontestedfinal.htm"),
    "ETV": ("Eaton Vance Corporation Eaton V", "Eaton Vance Tax-Managed Buy-Write Opportunities Fund is a closed-ended equity mutual fund launched…", "XNYS", "https://www.sec.gov/Archives/edgar/data/1300391/000094039420001524/noncontestedfinal.htm"),
    "EVN": ("Eaton Vance Municipal Income Tr", "Eaton Vance Municipal Income Trust is a close ended fixed income mutual fund launched and managed by…", "XNYS", "https://www.sec.gov/Archives/edgar/data/1300391/000094039420001524/noncontestedfinal.htm"),
    "EIM": ("100401", "Eaton Vance Municipal Bond Fund is a closed ended fixed income mutual fund launched and managed by…", "XASE", "https://www.sec.gov/Archives/edgar/data/1300391/000094039420001524/noncontestedfinal.htm"),
    "EOS": ("Eaton Vance Enhance Equity Inco", "Eaton Vance Enhanced Equity Income Fund II is a closed-ended equity mutual fund launched and managed…", "XNYS", "https://www.sec.gov/Archives/edgar/data/1300391/000094039420001524/noncontestedfinal.htm"),
    "ETX": ("Eaton Vance Municipal Income 20", "Eaton Vance Municipal Income 2028 Term Trust is a closed ended fixed income mutual fund launched and…", "XNYS", "https://www.eatonvance.com/content/dam/im/assets/publication/factsheet/eatonvanceclosedend/6928.pdf"),
    "OPP": ("RiverNorth/DoubleLine Strategic", "RiverNorth/DoubleLine Strategic Opportunity Fund, Inc.", "XNYS", "https://www.rivernorth.com/investments/opp/"),
}
_DEC21_KNOWN_VENUES={
    "XNYS": {"XNYS", "NYQ", "NYSE", "N"},
    "XASE": {"XASE", "ASE", "NYSE AMERICAN", "A"},
    "XNAS": {"XNAS", "NMS", "NASDAQ", "Q"},
}

# Six LSE-listed closed-end funds reported as EQUITY in the exact Dec22
# canonical index (SHA-256 f059e2dad7676a183a2a356ecf473a6ff94a3680329aed0f7bc757faea8c1e0a).
# The provider's region is a market label, not a certificate of domicile
# (PSH is Guernsey-incorporated). Check the GBp quotation, not PSHD's USD
# quotation or other venues. Never infer fund class from "trust" in a name.
_DEC22_LSE_FUND_REVIEWED=date(2026,12,22)
_DEC22_LSE_FUND_IDENTITIES={
    "ALW.L": ("ALLIANCE WITAN PLC ORD 2.5P", None, "GB00B11V7W98",
              "https://www.alliancewitan.com/legal-regulatory-information"),
    "FCIT.L": ("F&C INVESTMENT TRUST PLC ORD 6.", None, "GB00BS88V647",
               "https://www.londonstockexchange.com/en/quote/equity/FCIT/f-c-investment-trust-plc"),
    "JMGI.L": ("JPMORGAN EMERGING MARKETS GROWT", None, "GB00BMXWN182",
               "https://data.fca.org.uk/artefacts/NSM/DirectUpload/NI-000152223/NI-000152223_5493001VPQDYH1SSSR77-2026-06-30.html"),
    "PCT.L": ("POLAR CAPITAL TECHNOLOGY TRUST ", None, "GB00BR3YV268",
              "https://www.londonstockexchange.com/en/quote/equity/PCT/polar-capital-technology-trust-plc"),
    "PSH.L": ("PERSHING SQUARE HOLDINGS LTD OR", "Pershing Square Holdings, Ltd.", "GG00BPFJTF46",
              "https://pershingsquareholdings.com/https-pershingsquareholdings-com-pershing-square-holdings-ltd-psh-announces-the-approval-of-the-delisting-of-psh-shares-from-euronext-amsterdam/"),
    "SMT.L": ("SCOTTISH MORTGAGE INVESTMENT TR", None, "GB00BLDYK618",
              "https://www.londonstockexchange.com/en/quote/equity/SMT/scottish-mortgage-investment-trust-plc"),
}
_LSE_VENUES={"XLON","LSE","LONDON STOCK EXCHANGE"}

# Dec 23 canonical index SHA-256 b45a963bde00f244e7a0adc43a0d7cde79a0442870041f3cbee425bc0635074c.
# Independently reconciled current Nasdaq Trader otherlisted.txt (2026-12-23 07:00 ET)
# with the official common share class and the Yahoo history metadata's exact
# symbol, USD, ASE/NYQ, shortName and longName. Unlike an unverified numeric
# label, PDX's 170604 was directly paired with PIMCO Dynamic Income Strategy Fund
# in the same quote metadata. No other numeric label is inferred to be a fund.
_DEC23_CEF_REVIEWED=date(2026,12,23)
_DEC23_CEF_IDENTITIES={
    "EVV": ("316100", "Eaton Vance Limited Duration Income Fund is a closed-ended fixed income mutual fund launched and…", "XASE",
            "https://www.sec.gov/Archives/edgar/data/1222922/000119312526480132/d178119dncsrs.htm"),
    "MUJ": ("Blackrock MuniHoldings New Jers", "BlackRock MuniHoldings New Jersey Quality Fund, Inc.", "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1053988/000141036826103680/primary_doc.xml"),
    "PDX": ("170604", None, "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1756908/000141036826091411/primary_doc.xml"),
    "PTA": ("240905", "Cohen & Steers Tax-Advantaged Preferred Securities and Income Fund is a close-end fixed income mutual…", "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1793882/000141036826000852/primary_doc.xml"),
    "RMT": ("Royce Micro-Cap Trust, Inc.", None, "XNYS",
            "https://www.sec.gov/Archives/edgar/data/912147/000141036826022684/primary_doc.xml"),
    # Small Caps audit of actual published research, 17:21 UTC. Exact canonical
    # index f996825c86ceab5fdaa3e0540eced7bf0b07cff06d8f72b93c9db5eea4957a1a.
    # All seven NYQ/USD/EQUITY Yahoo metadata matched the official 17:11 UTC
    # NasdaqTrader otherlisted.txt (SHA-256 4d29d60c9d99f3499a5f5f6bd03904471622a6eac3bb6eff1b7c6382d1fe4bc5).
    "GUG": ("Guggenheim Active Allocation Fund", None, "XNYS",
            "https://portal.guggenheiminvestments.com/cef/fund/gug"),
    "IIM": ("Invesco Value Municipal Income", "Invesco Value Municipal Income Trust is a closed-ended fixed income mutual fund launched by Invesco Ltd.", "XNYS",
            "https://www.sec.gov/Archives/edgar/data/885601/000088560126000026/primary_doc.xml"),
    "IQI": ("Invesco Quality Municipal Income Trust", "Invesco Quality Municipal Income Trust is a closed-ended fixed income mutual fund launched by Invesco…", "XNYS",
            "https://www.sec.gov/Archives/edgar/data/885125/000088512526000025/primary_doc.xml"),
    "NKX": ("Nuveen California AMT-Free Qual", "Nuveen California AMT-Free Quality Municipal Income Fund is a closed ended fixed income mutual fund…", "XNYS",
            "https://documents.nuveen.com/Documents/Nuveen/Viewer.aspx?uniqueId=b66d6b75-d517-4bd8-bba1-11adbe3332dd"),
    "NMCO": ("Nuveen Municipal Credit Opportunities Fund", None, "XNYS",
             "https://documents.nuveen.com/Documents/Nuveen/Viewer.aspx?uniqueId=5B210B30-C848-4F20-8D25-B28FA39163F2"),
    "PFN": ("PIMCO Income Strategy Fund II", "PIMCO Income Strategy Fund II is a closed-ended fixed income mutual fund launched and managed by…", "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1296250/000141036826091405/xslFormN-CEN_X01/primary_doc.xml"),
    "WDI": ("Western Asset Diversified Income Fund", None, "XNYS",
            "https://www.franklintempleton.com/press-releases/closed-end-funds/2026/fund-announcement/01-27-2026-western-asset-diversified-income-fund-nyse-wdi-announces-portfolio-management-team-update"),
}

# Dec 24: all 14 closed-end fund identities in the actual 16:32 full scan
# with explicit closed-end company descriptions in the pinned canonical index.
# SEC N-CEN/N-CEN-A establishes class; the exact common-share names and NYSE
# listings independently matched Nasdaq Trader otherlisted.txt 2026-12-24 11:01 ET.
# Index SHA-256 a8af8428a4b006670ffe3d65fe3d50b7a6f432a95a0d9b23bdd7274aa14c18fb.
# Directory SHA-256 855d8b7c1a8827c37f0f05239e89da3f1fee854faec40b51e50d8a10d592df6e.
# PDT N-CEN references ARCD; the current directory and SEC issuer profile
# explicitly resolve the common share to NYSE, not a preferred share.
_DEC24_CEF_REVIEWED=date(2026,12,24)
_DEC24_CEF_IDENTITIES={
    'AVK': ('Advent Claymore Convertible Sec', 'Advent Convertible and Income Fund is a closed-ended fixed income mutual fund launched and managed by…', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1219120/000091318126000006/primary_doc.xml"),
    'BTT': ('BlackRock Municipal 2030 Target', 'Blackrock Municipal 2030 Target Term Trust is a closed end fixed income mutual fund launched by…', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1528437/000141036826103682/primary_doc.xml"),
    'FFA': ('First Trust Enhanced Equity Inc', 'First Trust Enhanced Equity Income Fund is a closed-ended equity mutual fund launched and managed by…', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1291334/000094040026009784/primary_doc.xml"),
    'GUT': ('The Gabelli Utility Trust', 'The Gabelli Utility Trust is a closed-ended equity mutual fund launched by GAMCO Investors, Inc.', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1080720/000094040026009897/primary_doc.xml"),
    'IGD': ('Voya Global Equity Dividend and', 'Voya Global Equity Dividend and Premium Opportunity Fund is a closed-ended equity mutual fund…', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1285890/000094040026015970/primary_doc.xml"),
    'NFJ': ('AllianzGI NFJ Dividend, Interes', 'Virtus Dividend, Interest & Premium Strategy Fund is a closed ended equity mutual fund launched and…', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1260563/000094040026012983/primary_doc.xml"),
    'PDT': ('John Hancock Premium Dividend F', 'John Hancock Premium Dividend Fund is a closed ended equity mutual fund launched and managed by John…', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/855886/000119312526008415/primary_doc.xml"),
    'TY': ('Tri Continental Corporation', 'Tri-Continental Corporation is a closed ended equity mutual fund launched and managed by Columbia…', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/99614/000141036826022554/primary_doc.xml"),
    'TYG': ('Tortoise Energy Infrastructure Corporation', 'Tortoise Energy Infrastructure Corporation is a closed ended equity mutual fund launched and managed…', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1268533/000089418926003668/primary_doc.xml"),
    'VCV': ('Invesco California Value Munici', 'Invesco California Value Municipal Income Trust is a closed-ended fixed income mutual fund launched…', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/895531/000089553126000025/primary_doc.xml"),
    'VGM': ('Invesco Trust for Investment Gr', 'Invesco Trust for Investment Grade Municipals is a closed-ended fixed income mutual fund launched by…', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/880892/000088089226000016/primary_doc.xml"),
    'VKQ': ('Invesco Municipal Trust', 'Invesco Municipal Trust is a closed-ended fixed income mutual fund launched by Invesco Ltd.', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/877463/000087746326000027/primary_doc.xml"),
    'VMO': ('Invesco Municipal Opportunity Trust', 'Invesco Municipal Opportunity Trust is a closed ended fixed income mutual fund launched by Invesco Ltd.', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/884152/000088415226000025/primary_doc.xml"),
    'WIW': ('Western Asset Inflation-Linked', 'Western Asset/Claymore Inflation-Linked Opportunities & Income Fund is a closed-ended fixed income…', "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1267902/000094040026003030/primary_doc.xml"),
}

# Dec 27 17:44 UTC: exact published canonical index SHA-256
# f39daa2c0d4647136486ef4d40678536fcdac25d44d8d8d0b3dc6a616dcd6025.
# Current NYQ listings in Nasdaq Trader otherlisted.txt (Dec 24 23:01 UTC,
# SHA-256 3cfbf2ca4f4eec516238d14caa7e8b7713fa5b7deea7df106ba28bc24d82b009)
# reconciled to SEC N-CEN common-share lines and BPRE's own N-CSR. Date-only
# scans apply the review prospectively from the following UTC date.
_DEC27_CEF_REVIEWED=date(2026,12,28)
_DEC27_CEF_IDENTITIES={
    "BCAT": ("BlackRock Capital Allocation Term Trust", None, "XNYS",
             "https://www.sec.gov/Archives/edgar/data/1809541/000141036826025352/primary_doc.xml"),
    "BDJ": ("Blackrock Enhanced Equity Divid",
            "BlackRock Enhanced Equity Dividend Trust is a closed-ended equity mutual fund launched by BlackRock, Inc.", "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1332283/000141036826025359/primary_doc.xml"),
    "BPRE": ("Bluerock Private Real Estate Fund", None, "XNYS",
             "https://www.sec.gov/Archives/edgar/data/1551047/000139834426021373/fp0101323-1_ncsr.htm"),
    "BTX": ("BlackRock Technology and Privat",
            "BlackRock Technology and Private Equity Term Trust is a mutual fund launched by BlackRock, Inc.", "XNYS",
            "https://www.sec.gov/Archives/edgar/data/1836057/000141036826102921/primary_doc.xml"),
}

# Dec29 actual canonical rows newly admitted after market rebuild. SEC N-CEN
# common-stock listing or DXYZ N-CSRS binds each exact issuer and NYSE symbol.
# Date-only research applies these prospectively, not to today's frozen archive.
_DEC29_CEF_REVIEWED=date(2026,12,30)
_DEC29_CEF_IDENTITIES={
    # Actual Dec29 17:48 UTC same-response history metadata bound EAD/USD/ASE
    # to shortName 238549 and longName Wells Fargo Advantage Funds - Allspring
    # Income Opportunities Fund. SEC N-CEN 0001410368-26-069074 and sponsor
    # dated NYSE American common-share identity confirm the closed-end fund.
    # This is not a generic inference from a numeric provider label.
    'EAD': ('238549', 'Wells Fargo Advantage Funds - Allspring Income Opportunities Fund is a closed-ended fixed income…', "XASE",
             'https://www.allspringglobal.com/globalassets/assets/public/pdf/press-releases/20260327-cef-press-release.pdf'),
    'DNP': ('DNP Select Income Fund, Inc.', None, "XNYS",
             'https://www.sec.gov/Archives/edgar/data/806628/000094040026000165/primary_doc.xml'),
    'DSL': ('DoubleLine Income Solutions Fun', 'DoubleLine Funds - DoubleLine Income Solutions Fund is a closed end fixed income mutual fund launched…', "XNYS",
             'https://www.sec.gov/Archives/edgar/data/1566388/000094040026049598/primary_doc.xml'),
    'DXYZ': ('Destiny Tech100 Inc.', 'Destiny 100 Exchange Listed Fund is a venture capital fund, and it is based in United States.', "XNYS",
             'https://www.sec.gov/Archives/edgar/data/1843974/000121390026095201/ea0302101-01_ncsrs.htm'),
    'ECC': ('Eagle Point Credit Company', 'Eagle Point Credit Company is a closed ended fund launched and managed by Eagle Point Credit…', "XNYS",
             'https://www.sec.gov/Archives/edgar/data/1604174/000160417426000002/primary_doc.xml'),
    'STK': ('Columbia Seligman Premium Technology Growth Fund', 'Columbia Seligman Premium Technology Growth Fund is a closed ended equity mutual fund launched and…', "XNYS",
             'https://www.sec.gov/Archives/edgar/data/1471420/000141036826022551/primary_doc.xml'),
}

# Dec30 canonical roster and Nasdaq Trader Dec30 directories: three SEC
# N-CEN identities. Cornerstone's current legal name is Strategic Investment
# Fund; SEC former-name evidence binds the exact provider Value Fund label.
# Exclude only prospectively from the scanner, not from canonical assets.
_DEC30_CEF_REVIEWED=date(2026,12,31)
_DEC30_CEF_IDENTITIES={
    "CHI": ("Calamos Convertible Opportuniti", "Calamos Convertible Opportunities and Income Fund is a closed ended fixed income mutual fund launched…", "XNAS",
            "https://www.sec.gov/Archives/edgar/data/1171471/000141036826000869/xslFormN-CEN_X01/primary_doc.xml"),
    "CHY": ("Calamos Convertible and High In", "Calamos Convertible and High Income Fund is a closed ended fixed income mutual fund launched by…", "XNAS",
            "https://www.sec.gov/Archives/edgar/data/1222719/000141036826000867/xslFormN-CEN_X01/primary_doc.xml"),
    "CLM": ("Cornerstone Strategic Value Fd", "Cornerstone Strategic Value Fund, Inc.", "XASE",
            "https://www.sec.gov/Archives/edgar/data/814083/000091047226003996/xslFormN-CEN_X05/primary_doc.xml"),
}

CONFIRMED_FUND_IDENTITIES={
    **{symbol:(name,source) for symbol,(name,_,_,source) in _DEC30_CEF_IDENTITIES.items()},
    **{symbol:(name,source) for symbol,(name,_,_,source) in _DEC29_CEF_IDENTITIES.items()},
    **{symbol:(name,source) for symbol,(name,_,_,source) in _DEC27_CEF_IDENTITIES.items()},
    **{symbol:(name,source) for symbol,(name,_,_,source) in _DEC24_CEF_IDENTITIES.items()},
    **{symbol:(name,source) for symbol,(name,_,_,source) in _DEC23_CEF_IDENTITIES.items()},
    **{symbol:(name,source) for symbol,(name,_,_,source) in _DEC22_LSE_FUND_IDENTITIES.items()},
    **{symbol:(name,source) for symbol,(name,_,_,source) in _DEC21_CEF_IDENTITIES.items()},
    **_DEC17_FUND_IDENTITIES,
    **_DEC14_FUND_IDENTITIES,
    **_DEC13_CEF_IDENTITIES,
    # Confirmed exchange tickers in the SEC-filed Aberdeen release, bound
    # to the exact names observed in Vestra (provider names may be truncated).
    "ASGI":("abrdn Global Infrastructure Inc",ABERDEEN_LISTING_SOURCE),
    # SEC CIK 884121 documents Tekla as the former name of NYSE HQL.
    "HQL":("TeklaLife Sciences Investors",ABERDEEN_LISTING_SOURCE),
    "IFN":("India Fund, Inc. (The)",ABERDEEN_LISTING_SOURCE),
    # Primary issuer/filing evidence for the exact canonical Watch listings.
    "ACP":("Aberdeen Income Credit Strategi",
           "https://www.aberdeeninvestments.com/docs?editionId=55d867bb-f9ed-4944-b6a9-1c9bcdf0af0d"),
    # SEC Form N-CEN, CIK 1717457: closed-end management company, Nasdaq CPZ.
    "CPZ":("Calamos Long/Short Equity & Dyn",
           "https://www.sec.gov/Archives/edgar/data/1717457/000141036826000868/primary_doc.xml"),
    # SEC CIK 1057861 explicitly ties the former Dreyfus name to NYSE DHF.
    "DHF":("Dreyfus High Yield Strategies F",
           "https://www.sec.gov/Archives/edgar/data/1057861/000105786120000006/lp1-430.htm"),
    "EIC":("Eagle Point Income Company Inc.",
           "https://www.eaglepointincome.com/"),
    "FPF":("First Trust Intermediate Durati",
           "https://www.ftportfolios.com/Retail/Cef/CefSummary.aspx?Ticker=FPF"),
    "DSU":("Blackrock Debt Strategies Fund,",
           "https://www.blackrock.com/us/individual/literature/press-release/11-20-2026-pr-2027-discount-management-program.pdf"),
    "ECAT":("BlackRock ESG Capital Allocation Term Trust",
            "https://www.blackrock.com/us/individual/literature/press-release/11-20-2026-pr-2027-discount-management-program.pdf"),
    "FFC":("Flaherty & Crumrine Preferred S",
           "https://www.sec.gov/Archives/edgar/data/1174164/000138713121005181/ffc-424b2_042821.htm"),
    "FINS":("Angel Oak Financial Strategies Income Term Trust",
            "https://www.sec.gov/Archives/edgar/data/1745059/000119312526488493/d107812dn2.htm"),
    "FTHY":("First Trust High Yield Opportunities 2027 Term Fund",
            "https://www.ftportfolios.com/Retail/cef/ceflist.aspx"),
    "GF":("New Germany Fund, Inc. (The)",
          "https://www.deutsche-am.com/en-us/products/closed-end-funds/GF-the-new-germany-fund-inc/"),
    "IIF":("Morgan Stanley India Investment Fund, Inc.",
           "https://www.sec.gov/Archives/edgar/data/916618/000141036826023635/primary_doc.xml"),
    "PAXS":("PIMCO Access Income Fund",
            "https://www.pimco.com/us/en/documents/5247cf24bf1548b13af1c353bc0001557e3c98b1890d2df2493e929961081f5a4218a3b9319ec0d701eebe1c19ca30bb7887ff9c1d426af13eee7ed78c4ab2b7"),
    "PCQ":("PIMCO California Municipal Income Fund",
           "https://www.pimco.com/us/en/documents/5247cf24bf1548b13af1c353bc0001557e3c98b1890d2df2493e929961081f5a4218a3b9319ec0d701eebe1c19ca30bb7887ff9c1d426af13eee7ed78c4ab2b7"),
    "VBF":("Invesco Bond Fund","https://www.invesco.com/us/en/financial-products/closed-end-funds.html"),
    "VCX":("Fundrise Growth Tech Fund, LLC",
           "https://www.sec.gov/Archives/edgar/data/1867090/000199937126026416/vcx-ncsrs_093026.htm"),
}


@lru_cache(maxsize=1)
def _sec_reviews():
    """Only bundled, prospectively reviewed positive entries; never fetch."""
    try:
        path=Path(__file__).with_name("sec_cef_reviewed.json")
        with path.open("rb") as source:
            raw=source.read(256_001)
        if len(raw)>256_000:
            return {}
        review=json.loads(raw)
        entries=review.get("entries")
        if review.get("schema")!="vestra_sec_cef_review_v1" or not isinstance(entries,dict) or len(entries)>256:
            return {}
        return entries
    except (OSError,ValueError,TypeError,AttributeError):
        return {}


def _reviewed_sec_source(symbol,row,as_of):
    evidence=_sec_reviews().get(symbol)
    if not isinstance(evidence,dict) or not isinstance(row,dict):
        return None
    if (evidence.get("ticker")!=symbol
            or not isinstance(evidence.get("canonical_name"),str)
            or row.get("name")!=evidence["canonical_name"]
            or (row.get("region"),row.get("currency"),row.get("quote_type"))
            !=("United States","USD","EQUITY")
            or (evidence.get("canonical_summary") is not None
                and row.get("business_summary")!=evidence["canonical_summary"])):
        return None
    try:
        start=date.fromisoformat(evidence["effective_on"])
        end=date.fromisoformat(evidence["review_by"])
        source=evidence["source_url"]
        if start<=as_of<end and re.fullmatch(
                r"https://www\.sec\.gov/Archives/edgar/data/\d{1,10}/\d{18}/primary_doc\.xml",
                source):
            return source
    except (KeyError,ValueError,TypeError):
        pass
    return None


@lru_cache(maxsize=1)
def _source_sec_reviews():
    """Positive exact issuer reviews from a pinned, noncanonical source roster."""
    try:
        raw=Path(__file__).with_name("sec_cef_source_reviewed.json").read_bytes()
        if len(raw)>256_000:return {}
        review=json.loads(raw);entries=review.get("entries")
        if (review.get("schema")!="vestra_sec_cef_source_review_v1" or not isinstance(entries,dict)
                or len(entries)>256 or not all(re.fullmatch(r"[a-f0-9]{64}",str(review.get(k) or ""))
                for k in ("source_index_sha256","source_proof_sha256","sec_ticker_map_sha256"))):return {}
        return entries
    except (OSError,ValueError,TypeError,AttributeError):return {}


def _reviewed_source_sec_fund(symbol,row,as_of):
    evidence=_source_sec_reviews().get(symbol)
    if not isinstance(evidence,dict) or not isinstance(row,dict):return None
    if (evidence.get("ticker")!=symbol or row.get("ticker")!=symbol or evidence.get("mic")!="XNYS"
            or row.get("name")!=evidence.get("source_name")
            or (row.get("region"),row.get("currency"),row.get("quote_type"))!=("United States","USD","EQUITY")):
        return None
    # Refuse a conflicting listing venue, including the observed source quote.
    for key in ("exchange","venue","mic"):
        value=row.get(key)
        if value is not None and (not isinstance(value,str) or value.strip().upper() not in _DEC21_KNOWN_VENUES["XNYS"]):return None
    quote=row.get("source_quote")
    if quote is not None and (not isinstance(quote,dict) or quote.get("ticker")!=symbol
            or quote.get("exchange")!="NYQ" or quote.get("currency")!="USD"
            or quote.get("quote_type")!="EQUITY" or quote.get("name")!=evidence["source_name"]):return None
    try:
        source=evidence["source_url"];cik=evidence["cik"];acc=evidence["accession"]
        if (date.fromisoformat(evidence["effective_on"])<=as_of<date.fromisoformat(evidence["review_by"])
                and re.fullmatch(r"\d{10}",cik) and re.fullmatch(r"\d{18}",acc)
                and source==f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc}/primary_doc.xml"
                and re.fullmatch(r"[a-f0-9]{64}",evidence["xml_sha256"])):return source
    except (KeyError,ValueError,TypeError):pass
    return None


def verified_fund_identity(symbol,row,as_of):
    return _fund_identity_source(symbol,row,as_of) is not None


def _fund_identity_source(symbol,row,as_of):
    source=_reviewed_sec_source(symbol,row,as_of) or _reviewed_source_sec_fund(symbol,row,as_of)
    if source is not None:
        return source
    evidence=CONFIRMED_FUND_IDENTITIES.get(symbol)
    name=row.get("name") if isinstance(row,dict) else None
    if evidence is None or not isinstance(name,str):
        return None
    reviewed=(ABERDEEN_LISTING_VERIFIED if evidence[1]==ABERDEEN_LISTING_SOURCE or symbol in WATCH_FUND_REVIEWED
              else FUND_IDENTITY_VERIFIED)
    if symbol in _DEC22_LSE_FUND_IDENTITIES:
        expected, summary, isin, source=_DEC22_LSE_FUND_IDENTITIES[symbol]
        if ((row.get("region"),row.get("currency"),row.get("quote_type"))
                !=("United Kingdom","GBp","EQUITY")
                or row.get("business_summary")!=summary
                or name.strip().casefold()!=expected.strip().casefold()):
            return None
        for field in ("exchange","venue","mic"):
            reported=row.get(field)
            if reported is not None and (not isinstance(reported,str)
                    or reported.strip().upper() not in _LSE_VENUES):
                return None
        for field in ("isin","ISIN"):
            reported=row.get(field)
            if reported is not None and (not isinstance(reported,str)
                    or reported.strip().upper()!=isin):
                return None
        return source if _DEC22_LSE_FUND_REVIEWED<=as_of<FUND_IDENTITY_REVIEW_BY else None
    if symbol in _DEC21_CEF_IDENTITIES or symbol in _DEC23_CEF_IDENTITIES or symbol in _DEC24_CEF_IDENTITIES or symbol in _DEC27_CEF_IDENTITIES or symbol in _DEC29_CEF_IDENTITIES or symbol in _DEC30_CEF_IDENTITIES:
        if symbol in _DEC30_CEF_IDENTITIES:
            batch,reviewed=_DEC30_CEF_IDENTITIES,_DEC30_CEF_REVIEWED
        elif symbol in _DEC29_CEF_IDENTITIES:
            batch,reviewed=_DEC29_CEF_IDENTITIES,_DEC29_CEF_REVIEWED
        elif symbol in _DEC27_CEF_IDENTITIES:
            batch,reviewed=_DEC27_CEF_IDENTITIES,_DEC27_CEF_REVIEWED
        elif symbol in _DEC24_CEF_IDENTITIES:
            batch,reviewed=_DEC24_CEF_IDENTITIES,_DEC24_CEF_REVIEWED
        elif symbol in _DEC23_CEF_IDENTITIES:
            batch,reviewed=_DEC23_CEF_IDENTITIES,_DEC23_CEF_REVIEWED
        else:
            batch,reviewed=_DEC21_CEF_IDENTITIES,_DEC21_CEF_REVIEWED
        _, summary, venue, _=batch[symbol]
        if ((row.get("region"),row.get("currency"),row.get("quote_type"))
                !=("United States","USD","EQUITY") or row.get("business_summary")!=summary):
            return None
        for field in ("exchange", "venue", "mic"):
            reported=row.get(field)
            if reported is not None and (not isinstance(reported,str)
                    or reported.strip().upper() not in _DEC21_KNOWN_VENUES[venue]):
                return None
    if symbol in _DEC17_FUND_IDENTITIES:
        if (row.get("region"),row.get("currency"),row.get("quote_type"))!=("United States","USD","EQUITY"):
            return None
        reviewed=DEC17_FUND_REVIEWED
    if symbol in _DEC14_FUND_IDENTITIES:
        if (row.get("region"),row.get("currency"),row.get("quote_type"))!=("United States","USD","EQUITY"):
            return None
        summaries=_DEC14_EXACT_SUMMARIES.get(symbol)
        if summaries is not None and row.get("business_summary") not in summaries:
            return None
        reviewed=DEC14_FUND_REVIEWED
    if symbol in _DEC13_CEF_IDENTITIES:
        if row.get("region")!="United States" or row.get("currency")!="USD":
            return None
        summaries=_DEC13_EXACT_SUMMARIES.get(symbol)
        if summaries is not None and row.get("business_summary") not in summaries:
            return None
        reviewed=DEC13_CEF_REVIEWED
    return (evidence[1] if reviewed<=as_of<FUND_IDENTITY_REVIEW_BY
            and name.strip().casefold()==evidence[0].casefold() else None)


# Listed issuer securities that are not common shares; kept separate from funds.
# The same SEC cover identifies DJT as common stock and DJTWW as warrants.
_VERIFIED_WARRANTS={
    "DJTWW":("Trump Media & Technology Group",
             "https://www.sec.gov/Archives/edgar/data/1849635/000143774926038509/R1.htm"),
}


def verified_warrant_identity(symbol,row,as_of):
    evidence=_VERIFIED_WARRANTS.get(symbol)
    if evidence is None or not isinstance(row,dict):
        return False
    name=row.get("name")
    return (DEC13_CEF_REVIEWED<=as_of<FUND_IDENTITY_REVIEW_BY
            and row.get("region")=="United States" and row.get("currency")=="USD"
            and isinstance(name,str) and name.strip().casefold()==evidence[0].casefold())


def exclude_verified_funds(rows, as_of):
    """Remove only unambiguous exact listing identities from an equity universe.

    Return the removed symbols and sources so the actual research denominator
    is auditable. Never apply ticker-only exclusions to conflicting issuers.
    """
    identities={}
    for row in rows:
        if not isinstance(row, dict):
            continue
        ticker=str(row.get("ticker") or "").strip().upper()
        if ticker:
            identities.setdefault(ticker,[]).append(row)
    removals={}
    for ticker,bucket in identities.items():
        sources={_fund_identity_source(ticker,row,as_of) for row in bucket}
        if len(sources)==1 and None not in sources:
            removals[ticker]=sources.pop()
    return ([row for row in rows if not isinstance(row, dict)
             or str(row.get("ticker") or "").strip().upper() not in removals],removals)


def exclude_verified_warrants(rows, as_of):
    """Remove only exact, unambiguous warrant identities from company scans."""
    identities={}
    for row in rows:
        if not isinstance(row,dict):
            continue
        ticker=str(row.get("ticker") or "").strip().upper()
        if ticker:
            identities.setdefault(ticker,[]).append(row)
    removals={ticker:_VERIFIED_WARRANTS[ticker][1]
              for ticker,bucket in identities.items()
              if all(verified_warrant_identity(ticker,row,as_of) for row in bucket)}
    return ([row for row in rows if not isinstance(row,dict)
             or str(row.get("ticker") or "").strip().upper() not in removals],removals)
