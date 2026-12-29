import csv
import sys


def main():
    path, column = sys.argv[1], sys.argv[2]
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if column not in (reader.fieldnames or []):
            print(f"error: no column {column!r}", file=sys.stderr)
            sys.exit(1)
        total = sum(float(row[column] or 0) for row in reader)
    print(f"{total:.2f}")


if __name__ == "__main__":
    main()
