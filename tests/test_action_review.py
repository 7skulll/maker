import json
import pytest
from maker.maker1.action_review import parse_beats, action_review


def sample(frames):
    return json.dumps(dict(beats=[dict(act_id="A", frames=frames, before="a", action="b", consequence="c")]))


@pytest.mark.parametrize("frames", [[-1,1,2], [0,1,3], [1,1,2], [0,2,1], [0,1,2.5]])
def test_out_of_range(frames):
    with pytest.raises(ValueError):
        parse_beats(sample(frames), {"A": 3})


def test_local_frames(tmp_path):
    assert action_review(tmp_path, None, tmp_path, [])["status"] == "missing"
    assert parse_beats(sample([0,1,2]), {"A": 3})[0].frames == (0,1,2)
    with pytest.raises(ValueError):
        parse_beats(sample([0,1,2]), {"B": 3})


def test_question_is_not_an_observable_action(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import maker.maker1.action_review as module

    manifest = SimpleNamespace(acts=[SimpleNamespace(act_id="A", duration_frames=3)])
    monkeypatch.setattr(module, "capture", lambda *args: {"status": "sampled"})
    data = json.loads(sample([0, 1, 2]))
    for action, warn in [("谁在旅行", True), ("能放心发送吗", True), ("手指离开按键", False)]:
        data["beats"][0]["action"] = action
        (tmp_path / "actions.json").write_text(json.dumps(data))
        result = action_review(tmp_path, manifest, tmp_path, [])
        assert result["status"] == "sampled"
        assert ("warning" in result) == warn
