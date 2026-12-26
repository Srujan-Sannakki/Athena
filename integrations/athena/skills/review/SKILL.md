---
name: review
description: Get a second opinion on the current change from the model configured in Athena. Use when the person asks for an Athena or independent review.
---

1. Collect the change with `git diff` (add `--staged` or a base branch if the person names one). If it exceeds 60,000 characters, review it in parts, by file.
2. Remove secrets and generated or lock files. The content goes to the model chosen in Athena.
3. Call `athena_review` with the objective the change must meet, including constraints and edge cases, and the diff as `content`.
4. Check every issue against the code yourself before reporting it. Say which are real, which are wrong, and why.
5. Do not edit code because of the review unless the person asked for fixes. A pass is one opinion, not proof: still run the tests.
