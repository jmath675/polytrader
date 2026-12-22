---
name: podcast-picks
description: How the betting-podcast pipeline works (Sharp or Square, The Favorites) and how to transcribe, backfill, extract and grade picks. Use for any task touching podcasts, expert picks, state/experts.csv or trends.md.
---

# Podcast picks pipeline

**Never transcribe in the session.** Whisper runs in GitHub Actions, for free. Read the committed transcripts.

## Pieces
| Step | File | Output |
|---|---|---|
| Transcribe (Whisper `base.en`, local, no API) | `tools/podcast.py [--show sharp\|favorites] [YYYY-MM-DD]` | `state/podcasts/<date>.txt`, `state/podcasts/favorites/<date>.txt` |
| Pull picks by keyword (no AI), match to Polymarket US spread, paper-bet, grade | `python -m polytrader.experts` | `state/experts.csv` |
| Trends summary | `tools/trends.py` | `state/trends.md` |
| Optional LLM extraction (free Ollama on the runner) | `tools/llm_extract.py` | `state/llm/` |

## Workflows (Actions tab, or `gh api -X POST repos/jmath675/polytrader/actions/workflows/<file>/dispatches -f ref=main`)
- `podcast.yml`: scheduled Thu (SHARP) and Sun (FINAL). Input `date` re-does one episode.
- `podcast-backfill.yml`: every pick show since `since`, 15 in parallel. Input `show` = sharp or favorites.
- `llm-extract.yml`: one job per model x episode.
- The Favorites is off (Josh, Dec 22). Its old transcripts and picks stay for grading; don't restart it.

## Rules
- An episode already in `state/podcasts/` is skipped. Delete the file to redo it.
- Picks seen after kickoff are graded for the record only, no bet.
- To add a show: add a line to `SHOWS` in `tools/podcast.py` (feed, title regex, out dir) and a parser in `polytrader/experts.py`.
- Parser changes: test on 2-3 saved transcripts first.
- Results go in `ideas.csv` as one row. Graded history: `backtest/fav5_graded_2026.csv`, `backtest/sos_key_picks_2026.csv`, `models/nfl/tests/trust_nfl.py`.
