"""Issuer-published fee disclosure snapshot, separate from historical returns."""
CHECKED = '2026-12-01'
FEES = {
 'SPY': {'gross_pct':.0945,'net_pct':.0945,'source':'https://www.ssga.com/us/en/institutional/etfs/state-street-spdr-sp-500-etf-trust-spy','note':'Published gross and net operating expense ratios.'},
 'QQQ': {'gross_pct':.18,'net_pct':.18,'source':'https://www.invesco.com/us/en/financial-products/etfs/invesco-qqq-trust-series-1.html','note':'Current published ratio; historical rates differed.'},
 'SPXL': {'gross_pct':.95,'net_pct':.84,'source':'https://www.direxion.com/product/daily-sp-500-bull-bear-3x-etfs','note':'Net includes acquired-fund fees. Issuer operating-expense limitation runs through September 1, 2027 and excludes swap financing and certain other costs.'},
 'TQQQ': {'gross_pct':.94,'net_pct':.78,'source':'https://www.proshares.com/our-etfs/leveraged-and-inverse/tqqq','note':'Issuer page displays 0.78% net but also cites a September 30, 2026 waiver end date, already past at verification. Continued waiver is not confirmed; gross is used for the illustrative estimate.'},
}

def disclosure():
    return {'checked':CHECKED,'funds':[{'ticker':t,**v} for t,v in FEES.items()], 'treatment':'Historical actual-fund prices already reflect fund expenses and financing effects; no expense ratio is subtracted again. Today’s published ratios are disclosures, not a reconstruction of historical fee rates. Cost examples assume an unchanged invested balance for one year and exclude costs outside the stated ratio.'}

def portfolio_fee(weights):
    return sum(weights.get(t,0)*v['gross_pct'] for t,v in FEES.items())
