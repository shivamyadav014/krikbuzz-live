"""Pure scoring invariants. Avoid touching a real project database."""
import os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

class CricketScoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.env=patch.dict(os.environ,{"DB_PATH":str(Path(cls.tmp.name)/"unit.sqlite"),"JWT_SECRET":"unit-secret-"+"x"*40,"OVERS_PER_INNINGS":"5"})
        cls.env.start()
        import main
        cls.m=main
    @classmethod
    def tearDownClass(cls):
        cls.m.db.close()
        cls.env.stop()
        cls.tmp.cleanup()
    def test_bucket_and_points(self):
        m=self.m
        self.assertEqual([m.bucket(x) for x in (0,5,6,10,11,20)],["0-5","0-5","6-10","6-10","11+","11+"])
        self.assertEqual(m.points("0-5","0-5"),10)
        self.assertEqual(m.points("0-5","6-10"),3)
        self.assertEqual(m.points("0-5","11+"),0)
        self.assertEqual(m.points("11+","6-10"),3)
    def test_legal_ball_extras_and_strike(self):
        m=self.m;s=m.initial_state()
        lead=s["striker"];other=s["nonStriker"]
        a,closed,_=m.make_ball(s,{"extra":"wide"})
        self.assertFalse(a["legal"]);self.assertEqual(s["legalBalls"],0);self.assertEqual(s["runs"],1);self.assertEqual(s["striker"],lead)
        b,closed,_=m.make_ball(s,{"runs":1})
        self.assertTrue(b["legal"]);self.assertEqual(s["legalBalls"],1);self.assertEqual(s["striker"],other)
        for _ in range(5): c,closed,total=m.make_ball(s,{"runs":0})
        self.assertTrue(closed);self.assertEqual(s["overs"],"1.0");self.assertEqual(total,2);self.assertEqual(s["runRate"],2)
        self.assertEqual(s["striker"],lead)
    def test_wicket(self):
        m=self.m;s=m.initial_state();name=s["striker"]
        b,closed,_=m.make_ball(s,{"wicket":True})
        self.assertTrue(b["wicket"]);self.assertEqual(s["wickets"],1);self.assertTrue(s["batters"][name]["out"]);self.assertEqual(s["legalBalls"],1)
        self.assertNotEqual(s["striker"],name)
