# Round 2: Polymarket-venue NFL indicators
Scripts: build.py (price at T-24/6/1h/last per rung, staleness), run.py (all ideas) -> results.csv.
Conventions: every rung converted to S(h)=P(home margin>h); either side bought at p or 1-p (NO assumed at 1-p, no bid/ask). EV cents/contract after fee .0695p(1-p), averaged per game first, SE clustered by game (across game means). Discovery = 2026 wk1-8, holdout = wk9+. Resolved 2026 games with T-1h prices: ~176 (89 disc/87 hold).
Data caveat: 2025 prices (~3h window) are post-resolution (0/1) at T-1h, so every 2025 EV row is 0/NaN and meaningless. 2025 is usable only for snapshot lines (idea 1b ATS).
PM-vs-SB gap is small: 2026 mean |gap| 0.40 pt at T-1h, only 47 games >=0.5, 2025 109 of 284.

1 PM-SB gap, bet toward SB: ATS vs SB close 53.8% disc (26 g) / 47.6% hold (21 g) / 2025 50.5% (109 g); priced EV +8c/-4c, SE ~10c. No edge. Gap>=1: 6+4 games, noise.
2 Ladder residual (LOO logit-linear fit, buy cheap rung): T-1h >=3c: -6.4c disc / +1.9c hold (t -2.5/+0.9) - sign flips. T-6h >=5c mid-price: +0.6c / +7.8c (t 0.2/2.5, 63 g holdout, win 52%); 5c T-6h all 118 g +3.0c t1.4. Only weakly alive; passes no discovery bar.
3 Tails: fav >80c at T-1h: 28 g disc (96.4% win, -1.3c), hold 9 g (+14.8c, 100%); all 116 g (+0.8c, SE 0.9) = fair; the "+9.4c" prior finding does not replicate with clustering. Dog 3-20c: -2.2c both halves (t -1.7 all); 2-10c: ~0. No tail mispricing; mild longshot overpricing in 3-20c.
4 Stale rungs (unchanged >=3h, PM line moved >=0.5): 19 games total (3 disc/16 hold), EV +19c/-4c, SE 7-12c. Too rare to judge.
5 Last-hour drift: 6h->1h move>=0.5: 5+12 games; momentum -1c/-14c, reversion -1.6c/+10c, SE 14-22c; 1h->last: 9 games. Inconclusive, leans reversion but unsupported.
Ranking: 2 (T-6h, >=5c, mid) > 1 (reject, small gap) ~ 3 (fair) > 5 > 4 (insufficient n).
