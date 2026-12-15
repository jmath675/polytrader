# round1_perf: luck/regression indicators (all null)
Features: rolling prior games only (shift, 16g sums for fumble/one-score/FG, 10g means for finishing/explosive), home minus away; bet AGAINST the lucky side at 0.5/1.0/1.5 disc-SD (pre-registered). Baselines (FG-by-distance, pts~EPA, EPA/play~SR) fit on 2012-13 only.
1 fumble_luck: (0.5*fum-lost)+(opp lost-0.5*opp fum). 2 onescore_record: wins-losses in <=8pt games. 3 finishing_vs_epa: points minus EPA-implied points (off minus allowed). 4 explosive_dep: EPA/play residual after success rate. 5 fg_luck: FG made-expected, own minus opponents' kicks vs team.
Result: fade win% 44-53%, holdout all <52.4; hold corr slightly POSITIVE (lucky teams cover a bit more), i.e. the market does not under-regress. See results.csv.
