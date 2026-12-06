import argparse
import json
from .source import source_volumes


def main():
    parser = argparse.ArgumentParser(prog="pcbdata")
    commands = parser.add_subparsers(dest="command", required=True)
    source = commands.add_parser("sources", help="Verify and enumerate original source volumes")
    source.add_argument("--indexes", required=True)
    args = parser.parse_args()
    if args.command == "sources":
        for row in source_volumes(args.indexes):
            print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
