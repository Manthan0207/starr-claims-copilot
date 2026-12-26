"""Reads and calculates one claim, to check that an installation works.

Run from the backend folder: uv run python -m evals.smoke
"""

import sys

from app.services.serialise import policy_from_json
from evals.change_cases import CASES, render
from evals.run import decide, read_file


def main() -> None:
    case = CASES[0]
    files = [read_file(content) for content in render(case)]
    _, _, result = decide(files, policy_from_json(case.policy), case.network, {}, case.id)
    print(f"{case.id}: {result['decision']}, payable {result['payable_amount']}")
    if (result["decision"], result["payable_amount"]) != (case.decision, case.payable):
        sys.exit(f"Expected {case.decision}, payable {case.payable}")


if __name__ == "__main__":
    main()
