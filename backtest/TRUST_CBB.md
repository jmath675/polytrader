# CBB model trust vs followed traders' picks (backtest)

(picks with no matched ESPN game: 486)

## Followed traders, sandbox fills since Nov 30: 6433 pre-game picks, 10 traders, 634 games
             n  avg_trust  avg_price    win    roi  roi_fee
edge                                                       
<-10c      986      0.347      0.501  0.540  0.081    0.044
-10..-5c   955      0.424      0.497  0.496 -0.003   -0.036
-5..0c    1207      0.476      0.500  0.501 -0.000   -0.034
0..5c     1177      0.519      0.494  0.515  0.041    0.005
5..10c     973      0.568      0.494  0.498  0.008   -0.026
>10c      1135      0.643      0.486  0.499  0.030   -0.006

Agree (edge>0): n 3285, ROI +0.027 (se 0.018) | Disagree: n 3148, ROI +0.024 (se 0.018)
By market (agree ROI / disagree ROI, n): moneyline +0.005 / +0.033 (634); spread +0.008 / +0.076 (2471); total +0.047 / -0.015 (3328)
One row per game x market x agree (clustering check): agree +0.009 (n 1338), disagree +0.034 (n 1317)
Brier: model 0.2570 vs price 0.2460 (lower is better)
