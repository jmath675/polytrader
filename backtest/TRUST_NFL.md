# NFL model trust vs trader picks (backtest)

## Top traders, Aug 27-Nov 29 (bets.csv, avg entry price): 4919 pre-game picks, 39 traders, 170 games
             n  avg_trust  avg_price    win    roi  roi_fee
edge                                                       
<-10c      391      0.461      0.601  0.675  0.135    0.104
-10..-5c   753      0.492      0.564  0.582  0.035    0.005
-5..0c    1246      0.507      0.531  0.561  0.040    0.008
0..5c     1300      0.512      0.488  0.500 -0.006   -0.039
5..10c     773      0.527      0.455  0.512  0.113    0.073
>10c       456      0.560      0.415  0.388 -0.097   -0.131

Agree (edge>0): n 2529, ROI +0.014 (se 0.023) | Disagree: n 2390, ROI +0.054 (se 0.020)
By market (agree ROI / disagree ROI, n): moneyline +0.003 / +0.081 (1053); spread +0.012 / +0.092 (2548); total +0.027 / -0.043 (1318)
One row per game x market x agree (clustering check): agree +0.001 (n 474), disagree +0.031 (n 460)
Brier: model 0.2285 vs price 0.2204 (lower is better)

##   first half: weeks 1-8: 3040 pre-game picks, 29 traders, 121 games
            n  avg_trust  avg_price    win    roi  roi_fee
edge                                                      
<-10c     253      0.470      0.610  0.672  0.127    0.096
-10..-5c  541      0.488      0.560  0.601  0.088    0.055
-5..0c    704      0.498      0.523  0.533 -0.002   -0.033
0..5c     751      0.524      0.499  0.507  0.011   -0.023
5..10c    510      0.535      0.462  0.480  0.049    0.011
>10c      281      0.551      0.409  0.391 -0.034   -0.072

Agree (edge>0): n 1542, ROI +0.015 (se 0.032) | Disagree: n 1498, ROI +0.052 (se 0.025)
By market (agree ROI / disagree ROI, n): moneyline +0.211 / +0.025 (620); spread -0.030 / +0.125 (1566); total -0.042 / -0.060 (854)
One row per game x market x agree (clustering check): agree +0.023 (n 340), disagree +0.041 (n 331)
Brier: model 0.2330 vs price 0.2239 (lower is better)

##   second half: weeks 9+: 1879 pre-game picks, 33 traders, 49 games
            n  avg_trust  avg_price    win    roi  roi_fee
edge                                                      
<-10c     138      0.444      0.584  0.681  0.151    0.120
-10..-5c  212      0.501      0.572  0.533 -0.098   -0.123
-5..0c    542      0.518      0.540  0.598  0.095    0.061
0..5c     549      0.495      0.473  0.490 -0.028   -0.060
5..10c    263      0.513      0.440  0.574  0.238    0.193
>10c      175      0.574      0.425  0.383 -0.197   -0.225

Agree (edge>0): n 987, ROI +0.013 (se 0.034) | Disagree: n 892, ROI +0.058 (se 0.032)
By market (agree ROI / disagree ROI, n): moneyline -0.294 / +0.160 (433); spread +0.079 / +0.038 (982); total +0.140 / -0.007 (464)
One row per game x market x agree (clustering check): agree -0.054 (n 134), disagree +0.008 (n 129)
Brier: model 0.2213 vs price 0.2146 (lower is better)

## Followed traders, sandbox fills since Nov 30: 829 pre-game picks, 12 traders, 29 games
            n  avg_trust  avg_price    win    roi  roi_fee
edge                                                      
<-10c      48      0.391      0.521  0.604  0.157    0.120
-10..-5c  108      0.445      0.517  0.472 -0.091   -0.120
-5..0c    186      0.482      0.505  0.505 -0.024   -0.056
0..5c     269      0.501      0.478  0.465 -0.013   -0.048
5..10c    131      0.528      0.455  0.473  0.057    0.018
>10c       87      0.598      0.457  0.333 -0.281   -0.307

Agree (edge>0): n 487, ROI -0.042 (se 0.051) | Disagree: n 342, ROI -0.020 (se 0.053)
By market (agree ROI / disagree ROI, n): moneyline -0.096 / -0.233 (82); spread -0.016 / +0.029 (452); total -0.067 / -0.035 (295)
One row per game x market x agree (clustering check): agree -0.027 (n 82), disagree -0.002 (n 79)
Brier: model 0.2524 vs price 0.2423 (lower is better)
