# Copyright (c) 2026 OptimAIze.
from __future__ import annotations

from optimaize_work.agent.engine import scripted_actions
from optimaize_work.agent.tools import parse_action


def test_parse_fenced_json_action():
    action = parse_action('prefix ```json\n{"thought":"ok","tool":"finish","args":{"summary":"done","output_path":"out/video.mp4"}}\n```')
    assert action is not None
    assert action.tool == "finish"
    assert action.args["output_path"] == "out/video.mp4"


def test_parse_bare_json_action():
    action = parse_action('{"thought":"x","tool":"list_files","args":{"path":"src"}}')
    assert action is not None
    assert action.tool == "list_files"
    assert action.args["path"] == "src"


def test_scripted_actions_contains_render_and_finish():
    actions = list(scripted_actions("make a video"))
    assert actions[0].tool == "run_command"
    assert "create-video" in actions[0].args["command"]
    assert any(a.tool == "run_command" and "remotion render" in a.args["command"] for a in actions)
    assert actions[-1].tool == "finish"
    assert actions[-1].args["output_path"] == "out/video.mp4"
