import numpy as np
import pytest

from app.video.vector_scene import frame, plan, process_plan


@pytest.mark.parametrize("size", [(1280, 720), (720, 1280)])
@pytest.mark.parametrize("steps", [
    ["Compress gas", "Raise pressure"], ["Dissolve", "Dissociate"], ["Inhale", "Exchange gases"],
    ["Change flux", "Induce emf"], ["Oxidation", "Electron transfer", "Reduction"],
    ["Transcription", "Translation"],
])
def test_process_frames_change_across_course_formats(size, steps):
    scene = {"visual_type": "process", "slide_title": steps[0], "visual_data": {"steps": steps}}
    spec = process_plan(scene, [], 8)
    opening = frame(size, spec, 0)
    closing = frame(size, spec, 1)
    assert closing.shape == (size[1], size[0], 3)
    assert np.any(opening != closing)


def test_invalid_model_geometry_falls_back():
    assert plan({"vector_scene":{"layers":[None, {"shape":"line","points":[]}] }}, [], 4) is None
