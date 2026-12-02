"""Inject or reverse one documented educational fault in prepared demo copies."""
import argparse
from pathlib import Path


def toggle(language, root, inject):
    root = Path(root)
    path = root / "src" / ("service.py" if language == "python" else "service.js")
    healthy, broken = (("rate = 0 if tax_rate is None else tax_rate", "rate = tax_rate") if language == "python"
                       else ("return stock[sku] ?? 0;", "return stock[sku];"))
    before, after = (healthy, broken) if inject else (broken, healthy)
    text = path.read_bytes().decode("utf-8")
    if text.count(before) != 1:
        raise ValueError("Source does not match the expected demo version; no file was changed")
    path.write_bytes(text.replace(before, after, 1).encode("utf-8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["inject", "restore"])
    parser.add_argument("--language", required=True, choices=["python", "node"])
    parser.add_argument("--path", required=True, help="Local clone of the demonstration repository")
    args = parser.parse_args()
    toggle(args.language, args.path, args.action == "inject")
    print("Demo source updated; tests and GitHub files were not changed.")
