# @author Daniel McCoy Stephenson
"""The rules of Ophidian, apart from any screen.

    ophidian.Ophidian (window, terminal; strata_view and the browser extend it)
        -> core.Game   the rules
        -> ports/*     what they need, one interface per file

  Port           Production adapter                          Test double
  Clock          adapters.SystemClock                        FakeClock
  Dice           adapters.SystemDice                         SeededDice
  SaveStore      progression.save.SaveManager                FakeSaves
  Leaderboard    arcade_scores.ArcadeScores, None off the web FakeLeaderboard
  UsageReporter  lib.trace_client.TraceClient                FakeUsage
  RunRecorder    recording.usd_recording.UsdRecording, None  FakeRecorder
  Stage          ophidian.Ophidian                           HeadlessGame

core and ports never import an adapter, a user interface or pygame
(tests/game/test_architecture.py enforces it).
"""
