import argparse
import json
from .source import source_volumes
from .client import Dataset


def main():
    parser = argparse.ArgumentParser(prog="pcbdata")
    commands = parser.add_subparsers(dest="command", required=True)
    source = commands.add_parser("sources", help="Verify and enumerate original source volumes")
    source.add_argument("--indexes", required=True)
    training = commands.add_parser("export-pairs", help="Export (schematics, PCBs) -> (schematics, PCBs) training samples")
    training.add_argument("--release", default="preview")
    training.add_argument("--release-revision", default="master")
    training.add_argument("--identity", required=True)
    training.add_argument("--cache-dir")
    training.add_argument("--age", default="age")
    training.add_argument("--split", choices=["all", "train", "validation", "test"], default="all")
    training.add_argument("--images", choices=["required", "available", "none"], default="required")
    images = training.add_mutually_exclusive_group()
    images.add_argument("--image-manifest")
    images.add_argument("--source-previews", action="store_true")
    training.add_argument("--out", required=True)
    for name in ("list", "history", "fetch", "object", "view"):
        command = commands.add_parser(name)
        command.add_argument("--release", default="20261206-v1")
        command.add_argument("--release-revision", default="master", help="Pin the release document's ModelScope commit")
        command.add_argument("--cache-dir")
        command.add_argument("--identity")
        command.add_argument("--age", default="age")
        command.add_argument("--allow-incomplete", action="store_true")
        if name in ("history", "fetch", "view"):
            command.add_argument("project_id")
        if name == "fetch":
            command.add_argument("revision_id")
        if name == "object":
            command.add_argument("object_id")
        if name in ("fetch", "object", "view"):
            command.add_argument("--out", required=True)
    args = parser.parse_args()
    if args.command == "sources":
        for row in source_volumes(args.indexes):
            print(json.dumps(row, ensure_ascii=False))
        return
    if args.command == "export-pairs":
        from .training import load_dataset, NoEligibleSamplesError
        from .images import SourcePreviewImages, ImageManifest
        renderer = ImageManifest(args.image_manifest) if args.image_manifest else SourcePreviewImages() if args.source_previews else None
        data = load_dataset(args.release, identity=args.identity, cache_dir=args.cache_dir, age=args.age,
                            split=args.split, renderer=renderer, release_revision=args.release_revision, images=args.images)
        try:
            print(data.export(args.out))
        except NoEligibleSamplesError as error:
            parser.exit(2, f"{error}: {args.out}\n")
        return
    dataset = Dataset(args.release, args.cache_dir, args.identity, args.age,
                      allow_incomplete=args.allow_incomplete, release_revision=args.release_revision)
    if args.command == "list":
        for row in dataset.entities():
            print(json.dumps(row, ensure_ascii=False))
    elif args.command == "history":
        print(json.dumps(dataset.history(args.project_id), ensure_ascii=False, indent=2))
    elif args.command == "fetch":
        print(dataset.fetch_revision(args.project_id, args.revision_id, args.out))
    elif args.command == "object":
        print(dataset.fetch_object(args.object_id, args.out))
    elif args.command == "view":
        print(dataset.view(args.project_id, args.out))


if __name__ == "__main__":
    main()
