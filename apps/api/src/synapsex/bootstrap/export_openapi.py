import argparse
import json
from pathlib import Path

from synapsex.bootstrap.app import app


def main() -> None:
    parser = argparse.ArgumentParser(description="Export the SynapseX API contract.")
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()

    # Export from the application without exposing the schema on the public server.
    schema = json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True)
    options.output.write_text(schema + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
