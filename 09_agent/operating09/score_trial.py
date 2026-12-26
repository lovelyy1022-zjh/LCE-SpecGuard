"""Load the frozen trial driver before older modules extend sys.path."""
from pathlib import Path
import argparse
import paired
import opscore


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    args = cli.parse_args()
    if Path(paired.__file__).resolve() != Path(__file__).resolve().with_name("paired.py"):
        cli.error("unexpected trial driver")
    opscore.grade(args.root)
