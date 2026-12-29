"""`transition: ink_flip` (inkflip.py): its keys, the variant drawn from a
seed, and real renders of the shader."""
from __future__ import annotations

from pathlib import Path

import pytest

from video_as_code import gltransitions, inkflip

from test_gltransitions import _built_plugin, no_plugin, plugin  # noqa: F401  (fixtures)


def _parse(raw=None, pair=("a", "b")):
    errors: list[str] = []
    return inkflip.parse(raw or {}, pair, "t", errors), errors


def _uniforms(service) -> dict[str, str]:
    return dict(item.split(":", 1) for item in dict(service.properties)["uniforms"].split())


def test_defaults(plugin):
    service, errors = _parse()
    assert errors == []
    assert service.service == "frei0r.gltransition"
    props = dict(service.properties)
    assert props["shader"] == str(inkflip.SHADER) and inkflip.SHADER.name == "ink_flip.glsl"
    assert props["progress"] == "0=0;-1=1"
    assert "=" not in props["uniforms"] and ";" not in props["uniforms"]
    uniforms = _uniforms(service)
    assert uniforms["direction"] == "1" and uniforms["ink"] == "1" and uniforms["perspective"] == "0.5"
    assert [float(v) for v in uniforms["background"].split(",")] == pytest.approx([238 / 255] * 3)


@pytest.mark.parametrize("index, name", enumerate(("door", "turn", "pass", "dive", "approach")))
def test_each_variant(plugin, index, name):
    service, errors = _parse({"variant": name})
    assert errors == [] and _uniforms(service)["variant"] == str(index)


def test_left_and_values(plugin):
    service, errors = _parse({"direction": "left", "ink": 0, "perspective": 1, "background": "#102030"})
    assert errors == []
    uniforms = _uniforms(service)
    assert (uniforms["direction"], uniforms["ink"], uniforms["perspective"]) == ("-1", "0", "1")
    assert [float(v) for v in uniforms["background"].split(",")] == pytest.approx([16 / 255, 32 / 255, 48 / 255])


def test_draw_is_stable_and_seeded():
    # (a literal: the same in every process, unlike random or hash())
    assert inkflip.draw(inkflip.VARIANTS, 0, ("a", "b")) == inkflip.draw(inkflip.VARIANTS, 0, ("a", "b"))
    assert [inkflip.draw(inkflip.VARIANTS, s, ("a", "b")) for s in range(4)] == ["approach", "pass", "dive", "approach"]
    assert {inkflip.draw(inkflip.VARIANTS, s, ("a", "b")) for s in range(100)} == set(inkflip.VARIANTS)
    assert {inkflip.draw(("door", "turn"), s, ("a", "b")) for s in range(100)} == {"door", "turn"}


def test_a_list_draws_from_it(plugin):
    for seed in range(20):
        service, errors = _parse({"variant": ["pass", "dive"], "seed": seed})
        assert errors == [] and _uniforms(service)["variant"] in ("2", "3")


def test_time_seed_is_one_per_process(plugin):
    assert inkflip.run_seed() == inkflip.run_seed() and 0 <= inkflip.run_seed() < 2**31
    assert _parse({"seed": "time"})[0] == _parse({"seed": "time"})[0]


@pytest.mark.parametrize(
    "raw, expected",
    [
        ({"variant": "spin"}, "approach"),
        ({"variant": []}, "variant"),
        ({"variant": ["door", "spin"]}, "spin"),
        ({"seed": "now"}, "time"),
        ({"seed": 1.5}, "seed"),
        ({"direction": "up"}, "left"),
        ({"ink": 2}, "ink"),
        ({"ink": True}, "ink"),
        ({"perspective": -1}, "perspective"),
        ({"background": "white"}, "#"),
    ],
)
def test_wrong_values(plugin, raw, expected):
    service, errors = _parse(raw)
    assert service is None and len(errors) == 1 and expected in errors[0], errors


def test_without_the_plugin(no_plugin):
    service, errors = _parse()
    assert service is None and "install-gl-transitions" in errors[0] and "ink_flip" in errors[0]
