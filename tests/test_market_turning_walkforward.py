#!/usr/bin/env python3
"""Smoke and leakage-contract checks for the research-only turning evaluator."""
import sys
import unittest
from unittest.mock import patch
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from market_turning_walkforward import evaluate, fit, predict, FEATURES, disjoint_closed_windows, CLOSED_WINDOW_SAMPLING

class TurningWalkforwardTests(unittest.TestCase):
    def test_constant_class_refuses_probability_model(self):
        train=[{"features":{k:1. for k in FEATURES},"label":0} for _ in range(100)]
        self.assertIsNone(fit(train,FEATURES))

    def test_train_only_standardization(self):
        train=[]
        for i in range(100):
            train.append({"features":{k:float(i%20) for k in FEATURES},"label":int(i%20>10)})
        model=fit(train,FEATURES)
        self.assertIsNotNone(model)
        self.assertGreater(predict(model,{k:19. for k in FEATURES},FEATURES),
                           predict(model,{k:0. for k in FEATURES},FEATURES))

    def test_closed_horizons_reject_shared_maturity_close(self):
        for horizon in (5,10,20,60):
            self.assertFalse(disjoint_closed_windows(100+horizon,100,horizon))
            self.assertTrue(disjoint_closed_windows(101+horizon,100,horizon))

    def test_walkforward_carries_disjoint_window_state_across_folds(self):
        start=date(2026,1,1)
        raw={"SPY":[{"date":(start+timedelta(days=i)).isoformat(),"close":100.0} for i in range(175)]}
        feature_rows={x["date"]:{k:1.0 for k in FEATURES} for x in raw["SPY"]}
        with patch.multiple("market_turning_walkforward",MIN_TRAIN=5,FOLD=8,PURGE=1,HORIZONS=(5,)), \
                patch("market_turning_walkforward.fit",return_value=object()), \
                patch("market_turning_walkforward.predict",return_value=.4), \
                patch("market_turning_walkforward.future_reversal_labels",
                      side_effect=lambda spy,index,**kw: {"top":index%2==0,"bottom":index%2==1}
                        if index+kw["forward"]<len(spy) else {"top":None,"bottom":None}):
            report=evaluate(raw, feature_rows=feature_rows)
        self.assertEqual(report["independence"],CLOSED_WINDOW_SAMPLING)
        for side in ("top","bottom"):
            folds=report["results"]["5"][side]["folds"]
            self.assertGreater(len(folds),2)
            for fold in folds:
                span=(date.fromisoformat(fold["last"])-date.fromisoformat(fold["first"])).days
                self.assertGreaterEqual(span,(fold["test_independent_anchors"]-1)*6)
            for previous, following in zip(folds,folds[1:]):
                self.assertGreater((date.fromisoformat(following["first"])-
                                    date.fromisoformat(previous["last"])).days,5)

    def test_inadequate_history_fails_closed(self):
        base=date(2020,1,1)
        raw={"SPY":[{"date":(base+timedelta(days=i)).isoformat(),
                      "close":100.0+i*.01} for i in range(200)]}
        self.assertFalse(evaluate(raw)["evaluated"])

if __name__=="__main__":
    unittest.main()
