# Intent: Know what a review costs, and cite what was found
Author: Lakshay. Status: draft.

## Problem
1. The comparison reports model calls per case, but not time, tokens or cost, so there is no way to say whether a change made a review faster or cheaper.
2. The agent finds 15 of the 16 passages it needs but gets only 4 to 6 of 10 appeal cases fully right. The saved report shows why for most of them: "retrieved but not cited".
3. With 10 appeal cases, one case moves the score by 0.1, so small improvements can't be told from noise.

## Proposed outcome
- Time, tokens and (when prices are set) cost per case in every comparison report, and one log line per model call with no letter text in it.
- 35 more cases, 50 in total, checked against the policy like the first 15.
- A change to the drafting rules aimed at the "retrieved but not cited" misses, measured before and after on all 50.

How we'll know it worked: answer correctness on the 50 cases goes up by more than the difference between two runs of the same code, and correct abstention does not go down. If it doesn't, the prompt change is dropped.

## Constraints
- `verify.py` does not change. Tests need no key.
- The first 15 cases and the saved reports are not edited.
