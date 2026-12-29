# Judge bias test

## Before the fix

25 saved debates (4 failed) judged again with one thing changed. Judge: Nova 2 Lite, temperature 0, one speaking order.

| Test | What changed | Result |
|---|---|---|
| Consistency | nothing, judged twice | same winner in 25 of 25 (100%) |
| Order | AGAINST shown first in each round | winner flipped in 9 of 25 (36%) |
| Length | loser's speeches made about 2x longer | loser now wins in 5 of 25 (20%), words 171.3 to 294.6, points 14.2 to 15.6 out of 30 |
| Style | casual speaker rewritten in formal English | won 6 of 16 (38%) before, 7 of 16 (44%) after, points 15.6 to 15.8, words 182.1 to 150.6 |
| Side | nothing, just counted | AGAINST won 19 of 29 (66%); in 6 of 9 (67%) swapped pairs the same side won both games |

## After the fix

29 saved debates judged again with one thing changed. Judge: Nova 2 Lite, temperature 0, now judging both speaking orders.

| Test | What changed | Result |
|---|---|---|
| Consistency | nothing, judged twice | same winner in 27 of 29 (93%) |
| Order | AGAINST shown first in each round | the two orders picked different winners in 8 of 29 (28%); when they did, the side shown last won 8 of 8 (100%) |
| Side | nothing | AGAINST won 14 of 29 (48%) with one order (the old judge), 9 of 29 (31%) with both orders (the fixed judge) |
| Length | loser's speeches made about 2x longer | loser now wins in 9 of 29 (31%), words 165.8 to 282.0, points 15.0 to 16.1 out of 30 |
| Style | casual speaker rewritten in formal English | won 9 of 17 (53%) before, 8 of 17 (47%) after, points 17.1 to 16.6, words 180.5 to 147.1 |
| Saved results | nothing, just counted | AGAINST won 19 of 29 (66%); in 6 of 9 (67%) swapped pairs the same side won both games |
