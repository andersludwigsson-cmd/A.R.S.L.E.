import sys,unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parents[1]/"custom_components/arsle/core"))
import notices as x
Z=timezone(timedelta(hours=1)); T=lambda h,m=0,d=27:datetime(2026,12,d,h,m,tzinfo=Z)
class Notices(unittest.TestCase):
    def test_cable(self):
        c=lambda d,t,soc=50,con="Unplugged",home=None:x.cable(d,t,"21:00:00",soc,con,80,home)
        d={}; self.assertFalse(c(d,T(20,59))); self.assertTrue(c(d,T(21))); self.assertFalse(c(d,T(21,1))); self.assertTrue(c(d,T(21,0,28)))
        for k in (dict(soc=80),dict(con="Plugged in")): d={}; self.assertFalse(c(d,T(21),**k)); self.assertFalse(c(d,T(22)))
        for k in (dict(soc=None),dict(con="Unknown"),dict(home=False)): d={}; self.assertFalse(c(d,T(21),**k)); self.assertTrue(c(d,T(22,30),home=True))
        self.assertFalse(x.cable({},T(21),None,50,"Unplugged",80,True))
    def night(self,levels,unplug=None):
        d={}
        for t,soc,active in levels: x.follow(d,t,soc,"Plugged in",active,80)
        if unplug: x.follow(d,unplug,80,"Unplugged",False,80)
        return d
    def test_morning(self):
        L=[(T(21,30,26),50,False),(T(4),50,True),(T(5),65,True),(T(6,41),80,True),(T(6,59),82,True)]
        r=x.morning(self.night(L),T(7),"07:00:00",80,True); self.assertTrue(r["ready"] and r["charged"]); self.assertEqual(r["soc"],82); self.assertEqual(r["reached"],T(6,41).timestamp())
        d=self.night(L,T(6,50)); self.assertTrue(x.morning(d,T(7),"07:00:00",80,True)); self.assertIsNone(x.morning(d,T(7,1),"07:00:00",80,True))
        self.assertFalse(x.morning(self.night(L[:3]),T(7),"07:00:00",80,True)["ready"])
        self.assertIsNone(x.morning(self.night(L),T(7),"07:00:00",80,False)); self.assertIsNone(x.morning(self.night(L,T(3)),T(7),"07:00:00",80,True)); self.assertIsNone(x.morning({},T(7),"07:00:00",80,True)); self.assertIsNone(x.morning(self.night(L),T(9,1),"07:00:00",80,True))
    def test_nothing_is_written_without_change(self):
        d=self.night([(T(22,0,26),50,False)]); b=repr(d); x.follow(d,T(23,0,26),50.2,"Plugged in",False,80); self.assertEqual(repr(d),b)
        x.follow(d,T(23,1,26),50,"Unplugged",False,80); b=repr(d); x.follow(d,T(23,30,26),50,"Unplugged",False,80); self.assertEqual(repr(d),b)
        x.follow(d,T(23,40,26),50,"Plugged in",False,80); self.assertEqual(d["night"],{"level":50})
    def test_every_text(self):
        for lang in ("sv","en","de",None):
            for kind in ("cable","ready","short","test"):
                for fun in (0,1):
                    for name in ("","Eva"):
                        for day in range(5):
                            for f in ({},dict(time="06:41",kwh=4.21,cost="7 EUR")):
                                title,text=x.write(lang,kind,fun,day,name,soc=62,target=80,**f); self.assertTrue(title and text); self.assertNotIn("{",text); self.assertNotIn("None",text); self.assertNotIn(" ,",text)
        self.assertEqual(x.write("sv","ready",0,0,soc=80,time="06:41",kwh=4.21,cost="7 EUR")[1],"80 %, klar 06:41, 4,2 kWh för 7 EUR.")
        self.assertEqual({frozenset(t) for t in x.TEXTS.values()}.__len__(),1)
if __name__=="__main__": unittest.main()
