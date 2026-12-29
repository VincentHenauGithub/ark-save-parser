"""python -m arkparse.basegen report <exports>
python -m arkparse.basegen render <exports> <output folder>
python -m arkparse.basegen learn <exports> <output folder> [--save <save.ark> ...] [--min-bases 3] [--compact]
python -m arkparse.basegen palette <save.ark> <template folder> [--radius 6000] [--text palette] [--wanted <exports>]
python -m arkparse.basegen rebuild <export> <output folder> --save <save.ark> (--templates <folder> | --templates-from <exports>)"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from arkparse.logging import ArkSaveLogger

from .analysis import assemblies, grid_report
from .corpus import EdgeKind, load_corpus


def _bases_from_saves(paths):
    """The bases of each save, reading one save at a time and letting it go afterwards."""
    import gc
    from arkparse.saves.asa_save import AsaSave
    from .corpus import from_save
    out = []
    for path in paths:
        save = AsaSave(path)
        try:
            found = from_save(save, f"{path.parent.name}/{path.stem}")
            print(f"{path}: {len(found)} bases, {sum(len(b.pieces) for b in found)} pieces")
            out.extend(found)
        finally:
            conn = getattr(save, "save_connection", None)
            if conn is not None and getattr(conn, "parsed_objects", None) is not None:
                conn.parsed_objects.clear()
            save.close()
            del save
            gc.collect()
    return out


def _rebuild(args) -> int:
    import shutil
    import tempfile
    from uuid import uuid4
    from arkparse.saves.asa_save import AsaSave
    from .corpus import Piece, read_export
    from .emit import emit, templates_from_exports
    from .linker import derive_links
    from .palette import TemplateStore

    if args.templates:
        store = TemplateStore(args.templates)
    elif args.templates_from:
        store = templates_from_exports(args.templates_from, Path(tempfile.mkdtemp(prefix="basegen_templates_")))
    else:
        raise SystemExit("--templates or --templates-from is needed")
    original = read_export(args.export)
    work = Path(tempfile.mkdtemp(prefix="basegen_save_")) / "work.db"
    AsaSave(args.save).store_db(work)
    save = AsaSave(path=work)
    new = {u: uuid4() for u in original.pieces}
    pieces = {new[u]: Piece(new[u], p.blueprint, p.transform) for u, p in original.pieces.items()}
    edges = derive_links(pieces)
    report = emit(save, pieces, edges, store, keystone=new.get(original.keystone))
    if args.out.exists():
        shutil.rmtree(args.out)
    report.base.store_binary(args.out)
    print(f"{len(report.base.structures)} of {len(pieces)} pieces, {len(edges)} links -> {args.out}")
    if report.missing_templates:
        print("no template for:", ", ".join(report.missing_templates))
    for uuid, props in report.dangling.items():
        print(f"{uuid} still refers outside the base in: {', '.join(props)}")
    save.close()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m arkparse.basegen")
    sub = parser.add_subparsers(dest="command", required=True)
    report = sub.add_parser("report", help="summarise the exported bases below a folder")
    report.add_argument("root", type=Path)
    render = sub.add_parser("render", help="write a preview PNG per exported base")
    render.add_argument("root", type=Path)
    render.add_argument("out", type=Path)
    learn = sub.add_parser("learn", help="learn sockets and attachments from exported bases")
    learn.add_argument("root", type=Path)
    learn.add_argument("out", type=Path)
    learn.add_argument("--save", type=Path, action="append", default=[],
                       help="also learn from the bases in this save (repeatable; read one at a time)")
    learn.add_argument("--min-bases", type=int, default=1, help="keep sockets seen in at least this many bases")
    learn.add_argument("--compact", action="store_true",
                       help="small files: base counts instead of names, at most 300 samples per attachment kind")
    learn.add_argument("--no-report", action="store_true", help="skip the leave-one-out report (slow on big saves)")
    palette = sub.add_parser("palette", help="harvest piece templates around the palette sign of a save")
    palette.add_argument("save", type=Path)
    palette.add_argument("out", type=Path)
    palette.add_argument("--radius", type=float, default=6000.0, help="uu around the sign (default 6000, 20 foundations)")
    palette.add_argument("--text", default="palette", help="text on the sign (default 'palette')")
    palette.add_argument("--wanted", type=Path, help="exports folder: report its classes that have no template")
    rebuild = sub.add_parser("rebuild", help="rebuild an exported base from its pieces' classes and places only")
    rebuild.add_argument("export", type=Path)
    rebuild.add_argument("out", type=Path)
    rebuild.add_argument("--save", type=Path, required=True,
                         help="a save of the target version; a copy is used, the save itself is not changed")
    rebuild.add_argument("--templates", type=Path, help="a template store (from `palette`)")
    rebuild.add_argument("--templates-from", type=Path, help="make templates from the exports below this folder")
    args = parser.parse_args(argv)

    ArkSaveLogger.disable_all_logs()
    if args.command == "palette":
        from arkparse.saves.asa_save import AsaSave
        from .palette import harvest
        result = harvest(AsaSave(args.save), args.out, radius=args.radius, text=args.text)
        print(f"{len(result.templates)} templates in {args.out}")
        for key, n in sorted(result.seen.items()):
            print(f"  {key}{f' ({n} near the sign)' if n > 1 else ''}")
        for line in result.skipped:
            print(f"  skipped {line}")
        if args.wanted:
            wanted = {p.class_name for b in load_corpus(args.wanted) for p in b.pieces.values()}
            missing = result.missing(wanted)
            print(f"{len(missing)} classes used in the exports have no template{':' if missing else ''}")
            for key in missing:
                print(f"  {key}")
        return 0

    if args.command == "rebuild":
        return _rebuild(args)

    bases = load_corpus(args.root)
    if args.command == "report":
        edges = Counter(f"{e.kind.value}{'' if e.both_ends else ' (one end)'}" for b in bases for e in b.edges)
        print(f"{len(bases)} unique bases, {sum(len(b.pieces) for b in bases)} pieces")
        for b in bases:
            if b.aliases:
                print(f"  {b.name} = {', '.join(b.aliases)}")
        print("edges:", dict(edges))
        print("grid:", json.dumps(grid_report(bases), indent=2))
    elif args.command == "render":
        from .render import render_base
        for b in bases:
            a = assemblies(b)
            path = render_base(b, args.out / f"{b.name.replace('/', '__')}.png", frame=a[0].frame if a else None)
            print(path)
    else:
        from .attachments import AttachmentModel
        from .categories import Category
        from .sockets import SocketTable, leave_one_out
        bases = list(bases) + _bases_from_saves(args.save)
        args.out.mkdir(parents=True, exist_ok=True)
        for kind in (EdgeKind.LINKED, EdgeKind.SUPPORT):
            table = SocketTable.learn(bases, kinds=(kind,))
            # Exported bases are picked by hand: whatever they do stays, whatever its count.
            exported = {b.name for b in bases if b.keystone is not None}
            kept = table.pruned(args.min_bases, keep=lambda s: bool(exported & set(s.bases))) \
                if args.min_bases > 1 else table
            kept.save(args.out / f"sockets_{kind.value}.json", with_bases=not args.compact)
            print(f"{kind.value}: {len(table)} sockets, {len(kept)} seen in >= {args.min_bases} bases kept")
            if not args.no_report:
                # Saves are held out whole: their bases are near copies of each other over time.
                r = leave_one_out(bases, kinds=(kind,), group=lambda b: str(b.path) if b.keystone is None else b.name)
                print(f"   leave-one-out {r['coverage']:.1%} of {r['relations']} relations of known pairs "
                      f"({r['novel_pair_relations']} more of pairs only one base or save has)")
                for (a, b), n in r["misses"][:5]:
                    print(f"   missed {n}x {a} -> {b}")
        categories = (Category.TURRET, Category.GENERATOR, Category.STORAGE) if args.compact else None
        model = AttachmentModel.learn(bases, categories) if categories else AttachmentModel.learn(bases)
        model.save(args.out / "attachments.json", max_samples=300 if args.compact else None)
        print(f"written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
