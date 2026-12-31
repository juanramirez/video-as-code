"""An effect as data: what each layer is, as a function of position and time.
Built by definition.py, turned into a shader by glsl.py; nothing here knows of
MLT or of GLSL."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional


@dataclass(frozen=True)
class Value:
    """A number, or an expression as text, and the line it's on."""
    source: "str | float"
    line: int


@dataclass(frozen=True)
class Param:
    default: float
    min: Optional[float] = None
    max: Optional[float] = None


@dataclass(frozen=True)
class Displace:
    kind: str  # "noise" | "image"
    amount: Value
    scale: Optional[Value] = None  # noise: cells across the frame's height
    seed: int = 0
    image: Optional[Path] = None


@dataclass(frozen=True)
class Mask:
    shape: str  # circle | rect | gradient | luma | image
    args: Mapping[str, Value]
    softness: Value
    invert: bool = False
    image: Optional[Path] = None


@dataclass(frozen=True)
class Layer:
    source: str  # "from" | "to" | "clip" | "color"
    color: Optional[tuple[float, float, float]]
    transform: Mapping[str, Value]  # only the keys written
    anchor: tuple[Value, Value]
    edge: str
    displace: Optional[Displace]
    adjust: Mapping[str, Value]  # `color:`: brightness, contrast, saturation
    mask: Optional[Mask]
    opacity: Value
    blend: str
    line: int


@dataclass(frozen=True)
class Effect:
    name: str
    kind: str  # "transition" | "filter"
    description: str
    duration: float
    params: Mapping[str, Param]
    background: Optional[tuple[float, float, float]]  # None: transparent (a filter's default)
    motion_blur: Optional[tuple[float, int]]  # (shutter, samples)
    layers: tuple[Layer, ...]  # bottom first
    shader: Optional[Path]
    path: Path
