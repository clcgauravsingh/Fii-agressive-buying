import io, pandas as pd, main

BULK = """Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price,Remarks
07-DEC-2026,ABC,ABC Ltd,GOLDMAN SACHS FUND (MAURITIUS) LTD,BUY,"1,000,000",300.00,-
07-DEC-2026,ABC,ABC Ltd,VANGUARD EMERGING MARKETS,BUY,200000,301.00,-
07-DEC-2026,ABC,ABC Ltd,HDFC MUTUAL FUND,BUY,5000000,300.00,-
07-DEC-2026,XYZ,XYZ Ltd,SOME FPI LLC,BUY,100000,100.00,-
07-DEC-2026,XYZ,XYZ Ltd,SOME FPI LLC,SELL,50000,100.00,-
07-DEC-2026,QQQ,QQQ Ltd,MORGAN STANLEY ASIA,SELL,900000,500.00,-
07-DEC-2026,RAM,RAM Ltd,RAMESH KUMAR,BUY,900000,500.00,-
"""

def test_analyze():
    deals = main.normalize(pd.read_csv(io.StringIO(BULK)), "BULK")
    hist = {"2026-12-04": {"ABC": 12.0}}
    res = {r["symbol"]: r for r in main.analyze(deals, hist)}
    assert set(res) == {"ABC", "XYZ"}                # HDFC MF, retail, net-sell excluded
    assert abs(res["ABC"]["net"] - (30 + 6.02)) < 1e-6
    assert res["ABC"]["streak"] == 2
    assert res["XYZ"]["net"] < main.MIN_CR           # 0.5 cr, below threshold
    assert "[STRONG]" in main.block(res["ABC"])

if __name__ == "__main__":
    test_analyze(); print("OK")
    deals = main.normalize(pd.read_csv(io.StringIO(BULK)), "BULK")
    print(main.block({r["symbol"]: r for r in main.analyze(deals, {"2026-12-04": {"ABC": 12.0}})}["ABC"]))
