import importlib.util
from pathlib import Path
import math
import unittest
from datetime import date,timedelta

spec=importlib.util.spec_from_file_location("recovery",Path(__file__).resolve().parents[1]/"scripts/prebreakout_recovery_setup.py")
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class RecoveryTests(unittest.TestCase):
    def bars(self):
        closes=[140-i*.65 for i in range(120)]
        closes += [65+5*math.sin(i*math.pi/10) for i in range(80)]
        closes += [64+i*.25 for i in range(20)]
        return [{"date":str(date(2025,1,1)+timedelta(days=i)), "close":x,"high":x+1,"low":x-1} for i,x in enumerate(closes)]
    def test_insufficient_history(self):
        self.assertIsNone(module.recovery_setup([],{},{}))
    def test_already_broken_resistance(self):
        bars=self.bars()
        bars[-1].update(close=100,high=101,low=99)
        self.assertIsNone(module.recovery_setup(bars,{},{}))
    def test_missing_evidence_not_neutral(self):
        self.assertIsNone(module.recovery_setup(self.bars(),{},{}))

if __name__=="__main__":
    unittest.main()
