# Try Athena with small inputs

[Studio setup](../README.md#run-your-first-task) · [Documentation](../docs/README.md)

Start from **New objective** for each example. After reviewing a preview, create the run and approve the displayed version.

## Orders by city

Attach [orders.csv](orders.csv) and enter “Sum revenue by city and tell me which rows were skipped.”

| Field | Choose |
| --- | --- |
| Group by | City |
| Amount column | Revenue |
| Unit or currency | INR for this example |

Goa should total 14.75 and Pune 9.00. The last Pune order has no revenue. Look for record 4 in the exclusions. The file itself carries no currency information.

## Sales by region

Attach [sales.csv](sales.csv), choose `region` and `amount`, then enter a unit. Expect East 5.00 and West 17.00. Try removing the missing value’s row and rerun. The totals should stay the same while the excluded count falls to zero.

## Meeting follow-ups

Attach [meeting.txt](meeting.txt) and enter “List the marked tasks and show where each came from.” Check that the two actions point to lines 2 and 4. The discussion on line 3 should stay out of the action list.

## Read a public repository

Start Studio without `--offline`. Open **Research sources**, enter a public GitHub repository URL and select **Collect evidence only**. Ask “What does this project say about installation?” Review the GitHub request before approving it. Open `sources.md` and follow a passage back to the source. This requires network access and does not call a model.
