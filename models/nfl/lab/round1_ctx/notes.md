# round1_ctx notes
Scripts: run.py (ATS/totals, 3 pre-registered variants each, thresholds fixed before holdout), ladder.py (Polymarket ladder, 2025 discovery / 2026 holdout, price = last obs <= kickoff-3h).
results.csv = evaluate.test_rule/test_total_rule + feature/outcome correlations (disc 2014-20, hold 2021-26). results_ladder.csv = ladder EV (cents after 0.0695p(1-p) fee) and centre-follow win%.
Indicators: LA lookahead (fav >=7 with next game div / primetime, bet dog), MO playoff motivation (alive vs dead, wk12+), REF prior-season referee total residual, LR big last ATS result fade, LAD ladder tails/centre. Also run and dropped: PT primetime-blowout fade, LD letdown after dog win (no signal).
Caveats: 2025 ladder has only 1-3 lines per game (n tiny, fitted sigma meaningless); 2026 ladder rows within a game are correlated, so n overstates information. Team standings are computed from game results in the file (no tiebreakers), "dead" = >=9 losses, "alive" = >=8 wins.
