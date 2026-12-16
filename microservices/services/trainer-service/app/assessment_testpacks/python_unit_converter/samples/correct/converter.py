import sys


CONVERSIONS = {
    "km": ("mi", 1 / 1.609344),
    "mi": ("km", 1.609344),
    "kg": ("lb", 2.2046226218),
    "lb": ("kg", 1 / 2.2046226218),
}


def main():
    parts = sys.stdin.readline().strip().split()
    try:
        if len(parts) != 2:
            raise ValueError("Enter a number and one supported unit")
        value = float(parts[0])
        unit = parts[1].lower()
        if unit not in CONVERSIONS:
            raise ValueError("Unsupported unit; use km, mi, kg, or lb")
        target, factor = CONVERSIONS[unit]
        print(f"{value * factor:.2f} {target}")
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
