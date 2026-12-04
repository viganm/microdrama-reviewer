import numpy as np

from app.pipeline import cuts, prosody, series


def test_yin_tracks_pitch():
    t = np.arange(16000) / 16000
    for f in (95, 180, 310):
        y = (0.3 * np.sin(2 * np.pi * f * t) + 0.1 * np.sin(4 * np.pi * f * t)).astype(np.float32)
        f0 = prosody.yin(y)
        assert abs(np.median(f0[f0 > 0]) - f) < 2


def test_time_map_follows_an_insertion():
    old = [(w, i * 0.5) for i, w in enumerate("the box is in the attic we open it tonight".split())]
    # three new words (1.5 s) inserted before "we": everything after shifts by 1.5 s
    words = "the box is in the attic right now so we open it tonight".split()
    new = [(w, i * 0.5) for i, w in enumerate(words)]
    f = cuts.time_map(old, new)
    t_old = 3.0   # "we" in the old cut
    t_new, anchored = f(t_old)
    assert anchored and abs(t_new - 4.5) < 0.3


def test_similarity_detects_same_episode():
    a = [(w, i) for i, w in enumerate("where is she in the dirt who dares trespass on dragon territory".split())]
    b = [(w, i) for i, w in enumerate("where is she in the dirt halt who dares trespass on dragon territory".split())]
    c = [(w, i) for i, w in enumerate("the clerk sells information anyone who pays gets a call".split())]
    assert cuts.similarity(a, b) > 0.8 > 0.3 > cuts.similarity(a, c)


def test_cast_names_follow_the_bible():
    data = {"characters": [{"name": "Jon Reed — night guard / narrator"}, {"name": "The Ferryman"}]}
    assert series._canonical("JON REED", data) == "Jon Reed"
    assert series._canonical("ferryman", data) == "The Ferryman"
