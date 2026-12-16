import sys


def main():
    value_text, unit = sys.stdin.readline().split()
    value = float(value_text)
    if value <= 0:
        print("Value must be positive")
        raise SystemExit(1)
    if unit == "km":
        print(f"{value * 0.621371:.2f} mi")
    elif unit == "kg":
        print(f"{value * 2.20462:.2f} lb")
    else:
        print("Unsupported conversion")


if __name__ == "__main__":
    main()
