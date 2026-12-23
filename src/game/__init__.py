# @author Daniel McCoy Stephenson
"""The rules of Ophidian, apart from any screen.

    ophidian.Ophidian   puts a game together (strata_view extends it)
        -> core.Game    the rules
        -> ports/*      what they need, one interface per file

  Port           Production adapter                          Test double
  Clock          adapters.SystemClock                        FakeClock
  Dice           adapters.SystemDice                         SeededDice
  SaveStore      progression.save.SaveManager                FakeSaves
  Leaderboard    arcade_scores.ArcadeScores, None off the web FakeLeaderboard
  UsageReporter  lib.trace_client.TraceClient                FakeUsage
  RunRecorder    recording.usd_recording.UsdRecording, None  FakeRecorder
  Stage          ui.interface.Interface                      HeadlessUi

Game is handed its Stage as `ui`. Interface is what every display shares; the
displays extend it, one per file: ui.text_interface.TextInterface (terminal),
ui.pygame_interface.PygameInterface (2D window),
strata_view.game.StrataInterface (3D window) and
strata_view.web.WebInterface (browser, a PygameInterface).

core and ports never import an adapter, a user interface or pygame
(tests/test_game_core.py enforces it).
"""
