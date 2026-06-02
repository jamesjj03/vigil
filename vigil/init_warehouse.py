from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    from .warehouse import connect, export_addresses_csv, import_existing_address_csv, initialize
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parent))
    from warehouse import connect, export_addresses_csv, import_existing_address_csv, initialize


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize the VIGIL truth warehouse.")
    parser.add_argument("--db-path", default="data/vigil.db")
    parser.add_argument("--address-csv", default="data/addresses.csv")
    parser.add_argument("--export", action="store_true")
    parser.add_argument("--export-limit", type=int, default=0)
    args = parser.parse_args()

    conn = connect(Path(args.db_path))
    try:
        initialize(conn)
        imported = import_existing_address_csv(conn, Path(args.address_csv))
        exported = 0
        if args.export:
            exported = export_addresses_csv(conn, Path(args.address_csv), args.export_limit or None)
        total = conn.execute("SELECT COUNT(*) FROM addresses").fetchone()[0]
    finally:
        conn.close()

    print(f"Warehouse initialized: {args.db_path}")
    print(f"CSV rows merged: {imported}")
    print(f"Warehouse address rows: {total}")
    if args.export:
        print(f"CSV rows exported: {exported}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
