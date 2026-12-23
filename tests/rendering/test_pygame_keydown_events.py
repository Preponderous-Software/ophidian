import pygame

from controls.keybindings import buildPygameActionKeys, buildPygameDirectionKeys


def test_pygame_key_tables_are_built_from_real_pygame_key_codes():
    # the fake pygame in tests/controls/test_keybindings.py proves the
    # shape of these tables but not that the attribute names exist; this
    # is what would catch a mistyped K_ name
    directionKeys = buildPygameDirectionKeys(pygame)
    actionKeys = buildPygameActionKeys(pygame)

    assert set(directionKeys) == {
        pygame.K_w,
        pygame.K_a,
        pygame.K_s,
        pygame.K_d,
        pygame.K_UP,
        pygame.K_LEFT,
        pygame.K_DOWN,
        pygame.K_RIGHT,
    }
    assert set(actionKeys) == {
        pygame.K_q,
        pygame.K_l,
        pygame.K_r,
        pygame.K_c,
        pygame.K_p,
        pygame.K_F11,
        pygame.K_SPACE,
    }


def test_pygame_unbound_key_is_ignored(pygameGame):
    game = pygameGame
    game.selectedSnakePart.setDirection(3)
    game.changedDirectionThisTick = False
    game.running = True

    assert game.ui.handleKeyDownEvent(pygame.K_z) is None

    assert game.selectedSnakePart.getDirection() == 3
    assert game.changedDirectionThisTick == False
    assert game.running == True


def test_pygame_direction_keys_set_direction_and_guard_against_reversal(pygameGame):
    game = pygameGame

    game.selectedSnakePart.setDirection(3)  # facing right
    game.changedDirectionThisTick = False
    game.ui.handleKeyDownEvent(pygame.K_LEFT)  # opposite of right: no-op
    assert game.selectedSnakePart.getDirection() == 3
    assert game.changedDirectionThisTick == False

    game.ui.handleKeyDownEvent(pygame.K_UP)
    assert game.selectedSnakePart.getDirection() == 0
    assert game.changedDirectionThisTick == True

    # already changed direction this tick: a second key is a no-op
    game.ui.handleKeyDownEvent(pygame.K_d)
    assert game.selectedSnakePart.getDirection() == 0

    game.changedDirectionThisTick = False
    game.ui.handleKeyDownEvent(pygame.K_a)
    assert game.selectedSnakePart.getDirection() == 1

    game.changedDirectionThisTick = False
    game.ui.handleKeyDownEvent(pygame.K_s)
    assert game.selectedSnakePart.getDirection() == 2

    game.selectedSnakePart.setDirection(2)  # facing down
    game.changedDirectionThisTick = False
    game.ui.handleKeyDownEvent(pygame.K_w)  # opposite of down: no-op
    assert game.selectedSnakePart.getDirection() == 2

    game.changedDirectionThisTick = False
    game.ui.handleKeyDownEvent(pygame.K_DOWN)
    assert game.selectedSnakePart.getDirection() == 2

    game.changedDirectionThisTick = False
    game.ui.handleKeyDownEvent(pygame.K_RIGHT)
    assert game.selectedSnakePart.getDirection() == 3


def test_pygame_l_key_toggles_tick_speed_limit(pygameGame):
    game = pygameGame
    startingValue = game.config.limitTickSpeed

    game.ui.handleKeyDownEvent(pygame.K_l)
    assert game.config.limitTickSpeed == (not startingValue)

    game.ui.handleKeyDownEvent(pygame.K_l)
    assert game.config.limitTickSpeed == startingValue


def test_pygame_f11_key_toggles_fullscreen(pygameGame):
    game = pygameGame
    startingValue = game.config.fullscreen

    game.ui.handleKeyDownEvent(pygame.K_F11)
    assert game.config.fullscreen == (not startingValue)

    game.ui.handleKeyDownEvent(pygame.K_F11)
    assert game.config.fullscreen == startingValue


def test_pygame_q_key_stops_the_game(pygameGame):
    game = pygameGame
    game.running = True

    game.ui.handleKeyDownEvent(pygame.K_q)

    assert game.running == False


def test_pygame_p_key_opens_shop_and_signals_restart(pygameGame, monkeypatch):
    # the graphical shop is an async loop of its own, so the key only asks
    # for it and the run loop opens it before the next frame - see
    # tests/rendering/test_pygame_run_loop.py for that half
    game = pygameGame
    calls = []

    async def recordShop():
        calls.append("shop")

    monkeypatch.setattr(game.ui, "runPygameShop", recordShop)

    result = game.ui.handleKeyDownEvent(pygame.K_p)

    assert game.ui.shopRequested is True
    assert result == "restart"
    assert calls == []


def test_pygame_r_key_reinitializes_level_and_signals_restart(pygameGame, monkeypatch):
    game = pygameGame
    calls = []
    monkeypatch.setattr(
        game, "checkForLevelProgressAndReinitialize", lambda: calls.append("reinit")
    )

    result = game.ui.handleKeyDownEvent(pygame.K_r)

    assert calls == ["reinit"]
    assert result == "restart"


def test_pygame_r_key_records_the_run_before_restarting(pygameGame):
    # regression test: the pygame branch of 'r' discarded the run's
    # obituary, currency and lifetime stats along with the text UI's (see
    # issue #113)
    game = pygameGame
    runsBefore = game.saveManager.data["lifetimeStats"]["totalRuns"]

    game.ui.handleKeyDownEvent(pygame.K_r)

    assert game.saveManager.data["lifetimeStats"]["totalRuns"] == runsBefore + 1
    assert game.saveManager.data["obituaries"][-1]["causeOfDeath"] == "restart"


def test_pygame_c_key_cycles_selected_cosmetic(pygameGame, monkeypatch):
    game = pygameGame
    calls = []
    monkeypatch.setattr(game, "cycleSelectedCosmetic", lambda: calls.append("cycle"))

    game.ui.handleKeyDownEvent(pygame.K_c)

    assert calls == ["cycle"]


def test_the_quit_key_is_not_bound_in_the_browser(pygameGame, monkeypatch):
    # a browser tab has nothing to quit to, so q would only leave a dead
    # canvas; every other key keeps its binding
    from ui import pygame_interface

    game = pygameGame
    monkeypatch.setattr(pygame_interface, "RUNNING_IN_BROWSER", True)

    game.ui.initializeKeyBindings()
    game.running = True
    game.ui.handleKeyDownEvent(pygame.K_q)

    assert game.running is True
    assert pygame.K_q not in game.ui.actionKeys
    assert pygame.K_p in game.ui.actionKeys
