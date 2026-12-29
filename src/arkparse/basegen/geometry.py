"""Rotations and base frames for laying out structures.

Positions are in Unreal units (uu); 300 uu is one foundation. A base frame is the
keystone's position and yaw: in it a base's pieces sit on a regular grid.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Tuple

from arkparse.parsing.struct.actor_transform import ActorTransform

Vec3 = Tuple[float, float, float]

CELL = 300.0
HALF_CELL = 150.0
LEVEL = 300.0


@dataclass(frozen=True)
class Quat:
    """A unit quaternion, kept with w >= 0."""
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    w: float = 1.0

    @staticmethod
    def of(transform: ActorTransform) -> "Quat":
        return Quat(*transform.as_quaternion()).normalised()

    @staticmethod
    def from_yaw(degrees: float) -> "Quat":
        half = math.radians(degrees) / 2
        return Quat(0.0, 0.0, math.sin(half), math.cos(half)).normalised()

    @staticmethod
    def from_axis_angle(axis: Vec3, degrees: float) -> "Quat":
        n = math.sqrt(sum(a * a for a in axis))
        half = math.radians(degrees) / 2
        s = math.sin(half) / n
        return Quat(axis[0] * s, axis[1] * s, axis[2] * s, math.cos(half)).normalised()

    def normalised(self) -> "Quat":
        n = math.sqrt(self.x ** 2 + self.y ** 2 + self.z ** 2 + self.w ** 2) or 1.0
        sign = -1.0 if self.w < 0 else 1.0
        return Quat(sign * self.x / n, sign * self.y / n, sign * self.z / n, sign * self.w / n)

    def __mul__(self, o: "Quat") -> "Quat":
        return Quat(
            self.w * o.x + self.x * o.w + self.y * o.z - self.z * o.y,
            self.w * o.y - self.x * o.z + self.y * o.w + self.z * o.x,
            self.w * o.z + self.x * o.y - self.y * o.x + self.z * o.w,
            self.w * o.w - self.x * o.x - self.y * o.y - self.z * o.z,
        ).normalised()

    def conjugate(self) -> "Quat":
        return Quat(-self.x, -self.y, -self.z, self.w)

    def rotate(self, v: Vec3) -> Vec3:
        # v' = v + 2w(q x v) + 2 q x (q x v)
        qx, qy, qz, w = self.x, self.y, self.z, self.w
        tx = 2 * (qy * v[2] - qz * v[1])
        ty = 2 * (qz * v[0] - qx * v[2])
        tz = 2 * (qx * v[1] - qy * v[0])
        return (v[0] + w * tx + (qy * tz - qz * ty),
                v[1] + w * ty + (qz * tx - qx * tz),
                v[2] + w * tz + (qx * ty - qy * tx))

    @property
    def yaw(self) -> float:
        """Heading in degrees (-180, 180]: where the piece's forward (+x) axis points, seen from above."""
        fx, fy, _ = self.rotate((1.0, 0.0, 0.0))
        if abs(fx) < 1e-9 and abs(fy) < 1e-9:
            # Forward points straight up or down; the heading follows the piece's right axis.
            rx, ry, _ = self.rotate((0.0, 1.0, 0.0))
            return math.degrees(math.atan2(ry, rx)) - 90.0
        return math.degrees(math.atan2(fy, fx))

    @property
    def tilt(self) -> float:
        """Angle in degrees between the piece's up (+z) axis and world up: 0 upright, 180 upside down."""
        return math.degrees(math.acos(max(-1.0, min(1.0, self.rotate((0.0, 0.0, 1.0))[2]))))

    def to_transform(self, position: Vec3) -> ActorTransform:
        t = ActorTransform()
        t.x, t.y, t.z = position
        t.pitch, t.roll, t.yaw = self.x, self.y, self.z
        return t


def wrap_degrees(a: float) -> float:
    """An angle in (-180, 180]."""
    a = math.fmod(a, 360.0)
    if a <= -180.0:
        a += 360.0
    elif a > 180.0:
        a -= 360.0
    return a


def snap_residual(value: float, step: float) -> float:
    """Distance from `value` to the nearest multiple of `step`."""
    return abs(value - round(value / step) * step)


def dominant_yaw(yaws: Iterable[float], symmetry: int = 4) -> float:
    """The yaw (in [0, 360/symmetry)) the given headings line up with, modulo `symmetry`-fold turns."""
    s = c = 0.0
    for y in yaws:
        a = math.radians(y * symmetry)
        s += math.sin(a)
        c += math.cos(a)
    return (math.degrees(math.atan2(s, c)) / symmetry) % (360.0 / symmetry)


@dataclass(frozen=True)
class Frame:
    """A base's own coordinate frame: origin and heading (yaw about world z)."""
    origin: Vec3
    yaw: float = 0.0

    @property
    def rotation(self) -> Quat:
        return Quat.from_yaw(self.yaw)

    def to_local(self, p: Vec3) -> Vec3:
        d = (p[0] - self.origin[0], p[1] - self.origin[1], p[2] - self.origin[2])
        return self.rotation.conjugate().rotate(d)

    def to_world(self, p: Vec3) -> Vec3:
        d = self.rotation.rotate(p)
        return (d[0] + self.origin[0], d[1] + self.origin[1], d[2] + self.origin[2])

    def rotation_to_local(self, q: Quat) -> Quat:
        return self.rotation.conjugate() * q

    def rotation_to_world(self, q: Quat) -> Quat:
        return self.rotation * q
