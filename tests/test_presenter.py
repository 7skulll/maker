import array
import shutil
import wave

import pytest
from typer.testing import CliRunner

from maker.maker1.cli import app
from maker.maker1.presenter import speech_levels


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_init_presenter(tmp_path):
    wav = tmp_path / "dry.wav"
    with wave.open(str(wav), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        out.writeframes(array.array("h", [0]*4000 + [2200, -2200]*4000 + [0]*4000).tobytes())
    levels = speech_levels(wav, 25)
    assert len(levels) == 25 and levels[0] == levels[-1] == 0 and levels[12] > .8
    root = tmp_path / "bundle"
    runner = CliRunner()
    args = ["init-presenter", str(root), str(wav), "--fps", "25"]
    for _ in range(2):
        result = runner.invoke(app, args)
        assert result.exit_code == 0, result.output
    target = root / "presenter.js"
    assert "drawMakerPresenter" in target.read_text()
    assert "makerVoiceAt" in target.read_text()
    target.write_text("manual")
    assert runner.invoke(app, args).exit_code != 0
    assert target.read_text() == "manual"
