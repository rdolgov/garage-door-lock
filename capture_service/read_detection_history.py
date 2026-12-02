#!/usr/bin/env python3
"""Read the Pi's rolling detector history without starting the camera service."""

import argparse
import json
from pathlib import Path
import sqlite3
import sys


DEFAULT_DATABASE = Path('/var/lib/garage-capture/detection-history.sqlite3')


def positive_id(value):
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError('expected a positive integer') from None
    if not 0 < number < 2**63:
        raise argparse.ArgumentTypeError('expected a positive 64-bit integer')
    return number


def page_size(value):
    number = positive_id(value)
    if number > 200:
        raise argparse.ArgumentTypeError('page size must be between 1 and 200')
    return number


def print_json(value):
    print(json.dumps(value, indent=2, allow_nan=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=DEFAULT_DATABASE,
                        help=f'local SQLite file (default: {DEFAULT_DATABASE.as_posix()})')
    commands = parser.add_subparsers(dest='command', required=True)
    listing = commands.add_parser('list', help='list metadata as JSON, newest record first')
    listing.add_argument('--limit', type=page_size, default=50, help='maximum rows (default: 50, maximum: 200)')
    listing.add_argument('--before-id', type=positive_id, help='return rows with IDs below this value')
    metadata = commands.add_parser('metadata', help='read one record as JSON')
    metadata.add_argument('id', type=positive_id)
    image = commands.add_parser('jpeg', help='retrieve the exact saved image')
    image.add_argument('id', type=positive_id)
    image.add_argument('--output', type=Path, metavar='PATH',
                       help='create a new file (default: write binary JPEG to stdout)')
    args = parser.parse_args(argv)

    from detection_history import DetectionHistoryReader

    try:
        history = DetectionHistoryReader(args.database)
        if args.command == 'list':
            print_json(history.entries(limit=args.limit, before_id=args.before_id))
            return
        record = history.record(args.id)
        if record is None:
            parser.exit(1, f'Record {args.id} is missing or expired.\n')
        details, jpeg = record
        if args.command == 'metadata':
            print_json(details)
        elif jpeg is None:
            parser.exit(1, f'Record {args.id} has metadata only.\n')
        elif args.output is None:
            sys.stdout.buffer.write(jpeg)
            sys.stdout.buffer.flush()
        else:
            with args.output.open('xb') as output:
                output.write(jpeg)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f'Could not read or export detection history. {exc}\n')


if __name__ == '__main__':
    main()
