"""Recommender rules (runs offline). Put this file in tests/."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import recommender
from library import Game

recommender.ONLINE = False


def test_no_history_gives_top_rated_on_supported_consoles():
    recs, heading = recommender.recommend([])
    assert len(recs) == 10 and heading.startswith("Top rated")
    assert all(r.platform in recommender.supported_platforms() for r in recs)
    assert recs[0].rating >= recs[-1].rating


def test_unknown_games_fall_back_to_top_rated():
    recs, heading = recommender.recommend([Game("Totally Unknown Homebrew", "pcsx2", "/x.iso", play_count=9)])
    assert heading.startswith("Top rated")


def test_played_games_drive_picks_and_owned_games_are_skipped():
    g = Game("Burnout 3 - Takedown", "pcsx2", "/ps2/Burnout 3 - Takedown (USA).iso", play_count=14)
    recs, heading = recommender.recommend([g])
    titles = [r.title for r in recs]
    assert heading.startswith("Picked for you")
    assert not any("Burnout 3" in t for t in titles)   # already owned, on any console
    assert "Burnout Revenge" in titles
