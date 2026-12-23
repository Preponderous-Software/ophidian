import os
from unittest.mock import Mock

import pytest

from game.core import SCORE_BOARD
from ophidian import Ophidian
from progression import save
from textui.textrenderer import TextRenderer


@pytest.fixture
def game(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(save, "DEFAULT_SAVE_PATH", os.path.join(tmp_path, "save.json"))
    monkeypatch.setattr(TextRenderer, "enableRawMode", lambda self: None)
    monkeypatch.setattr(TextRenderer, "disableRawMode", lambda self: None)
    game = Ophidian(useTextUI=True)
    assert game.arcadeScores is None, "the desktop game has no leaderboard"
    game.arcadeScores = Mock()
    game.arcadeScores.personalBest.return_value = 50
    game.ui.notify = Mock()
    return game


def bestsAnnounced(game):
    # a new level has news of its own (its name, its goal)
    messages = [call.args[0] for call in game.ui.notify.call_args_list]
    return [message for message in messages if "best" in message]


@pytest.mark.parametrize(
    "ending", ["restartRun", "checkForLevelProgressAndReinitialize"]
)
def test_a_finished_score_is_reported_once_and_reset(game, ending):
    game.score = 120
    getattr(game, ending)()
    game.arcadeScores.submit.assert_called_once_with(SCORE_BOARD, 120)
    game.arcadeScores.keepBest.assert_called_once_with(SCORE_BOARD, 120)
    assert bestsAnnounced(game) == ["New best score: 120!"]
    assert game.score == 0


def test_a_lower_score_is_sent_but_is_no_best(game):
    # the player may have signed in since the best was set
    game.score = 40
    game.restartRun()
    game.arcadeScores.submit.assert_called_once_with(SCORE_BOARD, 40)
    game.arcadeScores.keepBest.assert_not_called()
    assert bestsAnnounced(game) == []


def test_a_first_score_is_kept_without_a_fuss(game):
    game.arcadeScores.personalBest.return_value = 0
    game.score = 11
    game.restartRun()
    game.arcadeScores.keepBest.assert_called_once_with(SCORE_BOARD, 11)
    assert bestsAnnounced(game) == []


def test_no_score_is_not_reported(game):
    game.restartRun()
    game.arcadeScores.submit.assert_not_called()


def test_without_the_arcade_nothing_changes(game):
    game.arcadeScores = None
    game.score = 120
    game.restartRun()
    assert game.score == 0
