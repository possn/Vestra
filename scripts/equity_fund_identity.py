"""Shared exact, reviewed fund identity for company-only scanner universes."""
from datetime import date

# Review dated exact listings, not name heuristics. The provider can mark a
# closed-end fund's listed shares EQUITY even though it is not an operating
# issuer. Evidence is re-reviewable and deliberately expires; no live fetch.
FUND_IDENTITY_VERIFIED=date(2026,12,10)
FUND_IDENTITY_REVIEW_BY=date(2027,3,10)
ABERDEEN_LISTING_VERIFIED=date(2026,12,12)
WATCH_FUND_REVIEWED={"ACP","CPZ","DHF","EIC","FPF"}
ABERDEEN_LISTING_SOURCE=(
    "https://www.sec.gov/Archives/edgar/data/1635977/000110465926135177/tm2627282d9_ex99-xcx2.htm")
CONFIRMED_FUND_IDENTITIES={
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


def verified_fund_identity(symbol,row,as_of):
    evidence=CONFIRMED_FUND_IDENTITIES.get(symbol)
    name=row.get("name") if isinstance(row,dict) else None
    if evidence is None or not isinstance(name,str):
        return False
    reviewed=(ABERDEEN_LISTING_VERIFIED if evidence[1]==ABERDEEN_LISTING_SOURCE or symbol in WATCH_FUND_REVIEWED
              else FUND_IDENTITY_VERIFIED)
    return (reviewed<=as_of<FUND_IDENTITY_REVIEW_BY
            and name.strip().casefold()==evidence[0].casefold())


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
    removals={
        ticker:CONFIRMED_FUND_IDENTITIES[ticker][1]
        for ticker, bucket in identities.items()
        if all(verified_fund_identity(ticker,row,as_of) for row in bucket)
    }
    return ([row for row in rows if not isinstance(row, dict)
             or str(row.get("ticker") or "").strip().upper() not in removals],removals)
