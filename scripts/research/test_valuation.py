import unittest
from build_valuation import fit_signal
class PastOnlyValuationTests(unittest.TestCase):
 def test_held_out_current_ep_does_not_change_expected_ep(self):
  history=[{'ep':.03+i*.0005,'bond':.01+i*.001,'bill':.005+(i%4)*.001} for i in range(20)]
  a={'ep':.05,'bond':.04,'bill':.02};b={**a,'ep':.9}
  ra,ba,fa=fit_signal(history,a);rb,bb,fb=fit_signal(history,b)
  self.assertEqual(ba,bb);self.assertEqual(fa,fb);self.assertAlmostEqual(rb-ra,.85)
if __name__=='__main__':unittest.main()
