from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class WorkerMissingNumericSemanticsTests(unittest.TestCase):
    def test_null_safe_numeric_helper_prevents_number_null_zero_coercion(self):
        worker = read("worker.js")
        self.assertIn("function numberOrNull(node)", worker)
        self.assertIn("if (value === null || value === undefined || value === '') return null", worker)
        self.assertIn("const v = numberOrNull(node)", worker)
        self.assertNotIn("const v = Number(raw(node))", worker)
        self.assertNotIn("const n = Number(raw(v))", worker)

    def test_crypto_numeric_helper_never_converts_missing_evidence_to_zero(self):
        worker = read("worker.js")
        start = worker.index("function finiteNumber(v)")
        end = worker.index("async function fetchCryptoIntelligence", start)
        helper = worker[start:end]
        self.assertIn("v === null || v === undefined || v === ''", helper)
        self.assertIn("typeof v === 'boolean'", helper)
        self.assertIn("return Number.isFinite(x) ? x : null", helper)
        # Execute the real helper in Node, not merely its source text.
        import subprocess
        code = worker[start:end] + """
const assert = require('node:assert/strict');
for (const v of [null, undefined, '', true, false, 'not a number', Infinity]) {
  assert.equal(finiteNumber(v), null, String(v));
}
for (const v of [0, '0', -0.02, '12.5']) {
  assert.equal(finiteNumber(v), Number(v), String(v));
}
"""
        subprocess.run(["node", "-e", code], check=True, timeout=10, cwd=ROOT)

    def test_crypto_provider_probe_status_is_classified_without_raw_exceptions(self):
        worker = read("worker.js")
        verifier = read("scripts/verify_crypto_production.py")
        self.assertIn("provider_probe_status: providerStatus", worker)
        self.assertIn('"provider_probe_status": intel.get("provider_probe_status")', verifier)
        self.assertIn('cryptoGet("coingecko_global",', worker)
        self.assertIn('cryptoGet("bybit_eth_funding_hist",', worker)
        import subprocess
        start = worker.index("async function fetchCryptoObserved(")
        end = worker.index("async function fetchCryptoIntelligence(", start)
        code = worker[start:end] + """
const assert = require('node:assert/strict');
(async () => {
  const observed = {};
  const original = global.fetch;
  const run = (key) => fetchCryptoObserved(key, 'https://example.invalid', {}, 1000, observed);
  try {
    global.fetch = async () => ({ok:false,status:429});
    assert.equal(await run('limit'), null);
    assert.equal(observed.limit, 'http_429');
    global.fetch = async () => ({ok:true,json:async()=>{throw Error('bad JSON')}});
    assert.equal(await run('json'), null);
    assert.equal(observed.json, 'invalid_json');
    global.fetch = async () => {throw Object.assign(Error('timeout detail'),{name:'AbortError'})};
    assert.equal(await run('abort'), null);
    assert.equal(observed.abort, 'timeout');
    global.fetch = async () => {throw Error('credential or address detail')};
    assert.equal(await run('network'), null);
    assert.equal(observed.network, 'network_error');
    global.fetch = async () => ({ok:true,json:async()=>({data:5})});
    assert.deepEqual(await run('success'), {data:5});
    assert.equal(observed.success, 'ok');
    assert(!JSON.stringify(observed).includes('detail'));
  } finally {global.fetch = original;}
})().catch(err=>{console.error(err);process.exit(1)});
"""
        subprocess.run(["node", "-e", code], check=True, timeout=10, cwd=ROOT)

    def test_coinlore_global_fallback_contract_and_upstream_mapping(self):
        worker = read("worker.js")
        self.assertIn('cryptoGet("coinlore_global", "https://api.coinlore.net/api/global/"', worker)
        self.assertIn('source: globalData?.data ? "CoinGecko" :', worker)
        self.assertIn('(coinloreValid ? "CoinLore" : null)', worker)
        self.assertIn('finiteNumber(gl.total_mcap)', worker)
        self.assertIn('finiteNumber(gl.total_volume)', worker)
        self.assertIn('finiteNumber(gl.btc_d)', worker)
        self.assertIn('Array.isArray(globalThird)', worker)
        self.assertIn('coinloreValid ?', worker)

    def test_okx_funding_after_exact_contract_validation(self):
        import subprocess
        worker = read("worker.js")
        self.assertIn('cryptoGet("okx_btc_funding",', worker)
        self.assertIn('cryptoGet("okx_eth_funding",', worker)
        self.assertIn('okx_btc_oi_history', worker)
        self.assertIn('okx_eth_oi_history', worker)
        self.assertNotIn("void btcOkxOiHistory", worker)
        self.assertIn("open-interest-history?instId=BTC-USDT-SWAP&period=1Dutc&limit=35", worker)
        self.assertIn("open-interest-history?instId=ETH-USDT-SWAP&period=1Dutc&limit=35", worker)
        self.assertNotIn("open-interest-history?ccy=", worker)
        self.assertIn("btcOkxFundingPct", worker)
        self.assertIn("ethOkxFundingPct", worker)
        start = worker.index("  const okxFundingPct = (")
        end = worker.index("  const btcOkxFundingPct =", start)
        snippet = worker[start:end]
        code = """
const assert = require('node:assert/strict');
const finiteNumber = (v) => v === null || v === undefined || v === '' ? null :
    (Number.isFinite(Number(v)) ? Number(v) : null);
""" + snippet + """
assert.equal(okxFundingPct({code:'0',data:[{instId:'BTC-USDT-SWAP',fundingRate:'0.0001'}]}, 'BTC-USDT-SWAP'), 0.01);
assert.equal(okxFundingPct({code:'0',data:[{instId:'BTC-USDT-SWAP',fundingRate:'0'}]}, 'BTC-USDT-SWAP'), 0);
for(const payload of [
  {code:'1', data:[{instId:'BTC-USDT-SWAP',fundingRate:'0.001'}]},
  {code:'0', data:[{instId:'ETH-USDT-SWAP',fundingRate:'0.001'}]},
  {code:'0', data:[{instId:'BTC-USDT-SWAP',fundingRate:null}]},
  {code:'0', data:[{instId:'BTC-USDT-SWAP',fundingRate:'1.4'}]},
  {code:'0', data:[{instId:'BTC-USDT-SWAP',fundingRate:'n/a'}]},
]) assert.equal(okxFundingPct(payload, 'BTC-USDT-SWAP'), null);
"""
        subprocess.run(["node", "-e", code], check=True, timeout=10, cwd=ROOT)

    def test_okx_history_uses_exact_completed_daily_usd_intervals(self):
        import subprocess
        worker = read("worker.js")
        start = worker.index("function finiteNumber(v)")
        end = worker.index("async function fetchCryptoIntelligence(", start)
        code = worker[start:end] + """
const assert = require('node:assert/strict');
const now=Date.parse('2026-12-23T12:00:00Z'), day=86400000;
const end=Date.parse('2026-12-22T00:00:00Z');
const contract='BTC-USDT-SWAP';
const funding={code:'0',data:[{instId:contract}]};
const rows=Array.from({length:32},(_,i)=>[String(end-i*day),String(1000-i*10),String((1000-i*10)*.01),String(100000-i*1000)]);
const current=[String(end+day),'999999','9999.99','999999999'];
const evalRows=(data, f=funding, code='0')=>okxCompletedDailyOi({code,data},contract,f,now);
const result=evalRows([current,...rows]);
assert.equal(result.source,'OKX');
assert.equal(result.basis,'usd_notional');
assert.equal(result.last_completed_utc_date,'2026-12-22');
assert.equal(result.changes.d7,(100000/93000-1)*100);
assert.equal(result.changes.d30,(100000/70000-1)*100);
assert.equal(result.contract_changes.d7,(1000/930-1)*100);
assert.deepEqual(evalRows([...rows].reverse()),result);
assert.equal(evalRows(rows.filter((_,i)=>i!==4)).changes.d7,null);
assert.equal(evalRows(rows.slice(1)),null);
assert.equal(evalRows([rows[0],...rows]),null);
assert.equal(evalRows([...rows.slice(0,7),[rows[7][0],rows[7][1],rows[7][2],null],...rows.slice(8)]),null);
assert.equal(evalRows([...rows.slice(0,7),[rows[7][0],rows[7][1],rows[7][2]*2,rows[7][3]],...rows.slice(8)]),null);
assert.equal(evalRows(rows,{code:'0',data:[{instId:'ETH-USDT-SWAP'}]}),null);
assert.equal(evalRows(rows,funding,'1'),null);
assert.equal(evalRows([[String(end+2*day),'1','1','1'],...rows]),null);
"""
        subprocess.run(["node", "-e", code], check=True, timeout=10, cwd=ROOT)

    def test_crypto_regime_does_not_confuse_notional_with_contract_growth(self):
        import subprocess
        market = read("market.js")
        start = market.index("  function cryptoRegimeChange(")
        end = market.index("  async function loadCryptoMarket(", start)
        code = """
const assert=require('node:assert/strict');
const n=v=>v==null?null:Number(v);
const cryptoSigned=(v,d,s='')=>v==null?'—':(v>0?'+':'')+v.toFixed(d)+s;
""" + market[start:end] + """
const observed={btc:{open_interest_change_7d_pct:11.659,
  open_interest_history_evidence:{source:'OKX',contract:'BTC-USDT-SWAP',
    contract_changes:{d7:2.895}}}};
const result=cryptoRegimeChange({change_7d:13},observed);
assert.equal(result.label,'Sem mudança clara');
assert.match(result.parts[1],/contratos/);
assert.match(result.parts[1],/2.9%/);
assert.equal(cryptoRegimeChange({change_7d:13},{btc:{open_interest_change_7d_pct:8.4}}).label,'Apetite e interesse aberto a subir');
"""
        subprocess.run(["node", "-e", code], check=True, timeout=10, cwd=ROOT)

    def test_market_payload_uses_null_safe_numeric_reads(self):
        worker = read("worker.js")
        self.assertIn("const marketCap = firstFinite(numberOrNull(price.marketCap)", worker)
        self.assertIn("analyst_price_target_mean: target !== null && target > 0 ? target : null", worker)
        self.assertIn("current_ratio: numberOrNull(fd.currentRatio)", worker)
        self.assertIn("beta: numberOrNull(ks.beta)", worker)
        self.assertIn('missing_numeric_policy: "null"', worker)

    def test_missing_chart_closes_are_not_serialized_as_zero(self):
        worker = read("worker.js")
        self.assertIn("const close = numberOrNull(closes[i])", worker)
        self.assertIn("close !== null && close > 0", worker)
        self.assertNotIn("close:Number(closes[i])", worker)

    def test_new_market_cache_generation_does_not_reuse_zero_coerced_payloads(self):
        worker = read("worker.js")
        self.assertIn("market46:${canonical}", worker)
        self.assertNotIn("market41:${canonical}", worker)


if __name__ == "__main__":
    unittest.main(verbosity=2)
