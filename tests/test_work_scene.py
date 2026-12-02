from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.video.work_scene import angle_at, matches


def test_constant_force_scene_selection():
    assert matches({"formula_latex": r"W = F d \cos{\theta}"})
    assert not matches({"formula_latex": r"P = W / t"})


def test_force_reaches_vertical_on_spoken_cue():
    words = [{"word": "perpendicular,", "start": 7}]
    assert angle_at(0, 12, words) == 0
    assert angle_at(7, 12, words) == 90
    assert angle_at(12, 12, words) == 180
