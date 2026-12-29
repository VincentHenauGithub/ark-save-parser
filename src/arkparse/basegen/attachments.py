"""How turrets, generators and boxes sit on the piece supporting them, learned from real bases.

Unlike snapped pieces they can go anywhere on their support at any heading, so
instead of sockets this keeps samples: the offset in the support's frame and the
rotation relative to it, grouped by how the piece is mounted.
"""
from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from .categories import Category
from .corpus import CorpusBase, EdgeKind
from .geometry import Quat, Vec3
from .sockets import ATTACHMENT_CATEGORIES, Relation, shape_key


class Mount(str, Enum):
    TOP = "top"      # standing on it
    UNDER = "under"  # hanging upside down beneath it
    SIDE = "side"    # on its side, against it


def mount_of(rel: Relation) -> Mount:
    tilt = rel.rotation.tilt
    if tilt > 135:
        return Mount.UNDER
    if tilt > 45:
        return Mount.SIDE
    return Mount.TOP


@dataclass
class AttachmentSample:
    relation: Relation
    base: str


@dataclass
class AttachmentModel:
    """Samples per (attachment shape, support shape, mount), plus how many pieces of each
    kind share one support."""
    samples: Dict[Tuple[str, str, Mount], List[AttachmentSample]] = field(default_factory=lambda: defaultdict(list))
    per_support: Dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))  # category -> {n: supports}
    unsupported: Counter = field(default_factory=Counter)  # attachment shape -> count without a support

    @classmethod
    def learn(cls, bases: Iterable[CorpusBase], categories: Iterable[Category] = ATTACHMENT_CATEGORIES) -> "AttachmentModel":
        """Samples for pieces of `categories` (by default everything placed freely)."""
        categories = tuple(categories)
        model = cls()
        for base in bases:
            on: Dict[object, Counter] = defaultdict(Counter)
            supported = set()
            for e in base.edges_of(EdgeKind.SUPPORT):
                piece, support = base.pieces[e.source], base.pieces[e.target]
                if piece.category not in categories:
                    continue
                rel = Relation.between(support.position, support.rotation, piece.position, piece.rotation)
                key = (shape_key(piece.class_name), shape_key(support.class_name), mount_of(rel))
                model.samples[key].append(AttachmentSample(rel, base.name))
                on[support.uuid][piece.category.value] += 1
                supported.add(piece.uuid)
            for counts in on.values():
                for cat, n in counts.items():
                    model.per_support[cat][n] += 1
            for p in base.pieces.values():
                if p.category in categories and p.uuid not in supported:
                    model.unsupported[shape_key(p.class_name)] += 1
        return model

    def mounts(self, attachment: str, support: str) -> Counter:
        """How often each mount was seen for this pair."""
        a, s = shape_key(attachment), shape_key(support)
        return Counter({m: len(v) for (ka, ks, m), v in self.samples.items() if ka == a and ks == s})

    def supports_for(self, attachment: str) -> Counter:
        a = shape_key(attachment)
        out = Counter()
        for (ka, ks, _), v in self.samples.items():
            if ka == a:
                out[ks] += len(v)
        return out

    def sample(self, attachment: str, support: str, mount: Optional[Mount] = None,
               rng: Optional[random.Random] = None) -> Optional[Relation]:
        """A placement seen in a real base for this pair (and mount), or None if never seen."""
        rng = rng or random
        a, s = shape_key(attachment), shape_key(support)
        pool = [x for (ka, ks, m), v in self.samples.items() if ka == a and ks == s and (mount is None or m == mount)
                for x in v]
        return rng.choice(pool).relation if pool else None

    def save(self, path: Path, max_samples: Optional[int] = None, seed: int = 0) -> None:
        """Write the model as JSON; with `max_samples`, at most that many (randomly chosen)
        samples per (attachment, support, mount)."""
        rng = random.Random(seed)

        def keep(v):
            return v if max_samples is None or len(v) <= max_samples else rng.sample(v, max_samples)

        def rel_json(r: Relation):
            q = r.rotation
            return [round(c, 2) for c in r.offset] + [round(c, 6) for c in (q.x, q.y, q.z, q.w)]
        data = {
            "samples": [{"attachment": a, "support": s, "mount": m.value,
                         "relations": [rel_json(x.relation) for x in kept], "bases": [x.base for x in kept]}
                        for (a, s, m), v in self.samples.items() for kept in (keep(v),)],
            "per_support": {k: dict(v) for k, v in self.per_support.items()},
            "unsupported": dict(self.unsupported),
        }
        Path(path).write_text(json.dumps(data))

    @classmethod
    def load(cls, path: Path) -> "AttachmentModel":
        data = json.loads(Path(path).read_text())
        model = cls()
        for d in data["samples"]:
            for r, b in zip(d["relations"], d["bases"]):
                rel = Relation(tuple(r[:3]), Quat(*r[3:]).normalised())
                model.samples[(d["attachment"], d["support"], Mount(d["mount"]))].append(AttachmentSample(rel, b))
        for k, v in data["per_support"].items():
            model.per_support[k] = Counter({int(n): c for n, c in v.items()})
        model.unsupported = Counter(data["unsupported"])
        return model


def default_model() -> AttachmentModel:
    """The attachment model shipped with arkparse (`assets/basegen/attachments.json`), for
    turrets, generators and storage. Rebuild it with `python -m arkparse.basegen learn`."""
    from importlib.resources import as_file, files
    with as_file(files("arkparse.assets") / "basegen" / "attachments.json") as path:
        return AttachmentModel.load(path)
