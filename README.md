# Athena

Athena is a workflow engine for turning a request into a plan you can review, approve, and run. It gives you a record of the steps taken and the checks behind the result. When a check fails, Athena flags the run for review and withholds the output.

The longer-term goal is to coordinate people, AI agents, and tools in workflows that can recover from interruptions. A run should retain the approved plan, resume eligible work after a worker stops, and publish a single accepted result with evidence of what was checked.

## Current milestone

Athena runs one local workflow in the terminal using only Python's standard library. It reads a CSV, asks for approval, totals amounts by region, and independently recalculates the totals and row counts before emitting the result. The included example gives you a result you can check by hand.

## Try it

From this folder, run:

```sh
python3 athena.py examples/sales.csv
```

Read the plan and enter `y` to approve. Athena emits `East,5.00` and `West,17.00` as CSV and reports three included rows and one excluded row. You can redirect standard output to save the CSV. The plan, prompt and check status go to standard error and stay visible in the terminal.

```sh
python3 athena.py examples/sales.csv > totals.csv
python3 athena.py examples/sales.csv --demo-bad-result
python3 -m unittest discover -s tests -v
```

The second command deliberately changes a total. Approve the demo to see Athena mark it as needing review and emit no result.

## What to read first

- `examples/sales.csv` contains the four sample rows.
- `athena.py` reads and validates the CSV, displays the plan, waits for approval, calculates totals, and checks the result. The calculator uses integer cents. Verification uses decimal arithmetic and reads the same approved input bytes again.
- `tests/test_athena.py` covers approval, cancellation, verification failure, and input handling.

Inputs are UTF-8 CSV files up to 5 MiB. The header contains `region` and `amount`. Blank amounts are counted and excluded, and malformed amounts stop the run. Approval lives only for the current terminal invocation. Persistent runs and versioned plan review are the next milestone.
