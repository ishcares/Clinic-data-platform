# Design

## How it works

```
4 CSV files -> load as text -> clean -> made-up IDs + shifted dates -> private.duckdb -> counts of 10 or more
               (in memory)     (in memory)                              (on disk)
```

- **Real names and IDs are never saved.** Raw data stays in memory. Only the private tables and two reports are written.
- **Nothing disappears silently.** Every removed row is logged with its file, line, rule and reason. The row itself is
  not copied, because the log is an output too. If any line cannot be accounted for, the run stops.
- **The output lists what to keep, not what to hide.** Names, addresses, SSN, licence, passport, visit and payer IDs,
  places and costs are not on the list. One made-up ID per patient stands in for all of them.
- **Made-up IDs use HMAC with a secret key.** With a plain hash, anyone who knows a real ID could hash it and find the
  patient.
- **Dates move back 1 to 365 days, the same for all of a patient's dates.** Age is saved before shifting, because a leap
  day can change it by a day. Each run checks that the same patients match before and after.
- **One door to the answers.** The command line and the web API both use the same `ask()` function, so the refusals
  cannot be skipped.
- **A question is a settings file.** Drug, diagnosis, lab, limits, age and timing can change without new code.

## Several queries that together reveal one person

Refusing small counts is not enough. If 40 patients match one question and 39 match a slightly narrower one, the
difference is one person. To handle this, I would keep a log of answered questions and compare the **patients** behind a
new question with those behind each earlier one. If the groups differ by 1 to 9 patients, the new question is refused.
Comparing only the counts would not work, because two unrelated groups can have similar sizes. Three or more questions
can still be combined to get around this, so a real system also needs a question limit per researcher and small random
changes to the counts. This is not coded yet.

## Limits

- The private database is not anonymous. Gender, race, shifted dates and rare diagnoses remain, so researchers should
  only get counts, not the file. Anyone with the key and the real IDs can link patients again.
- Only `YYYY-MM-DD` dates are accepted. `03/04/2020` is rejected, because it could be March or April.
- Possible ranges are set only for HbA1c and glucose. A lab that is not in the reference list uses its most common unit.
- Brand names are translated only for the brands in this data. An unknown brand keeps its own name.
- Each record must fit on one line. A line break inside quotes stops the run with a message.
- 2,222 records dated after the patient's death are kept. Most are death certificates and yearly scores.

## Left out, and why

- **Logins for the web API:** it only listens on this computer. On a network, each researcher would need an account.
- **Lab results written as free text, such as ECG traces:** nobody can promise that free text has no identifying detail.
- **Why a medication stopped:** the files never say, so `stop_status` records only what is known.

## AI log

Claude Code wrote the code. I set the rules and approved the cleaning decisions. Main mistakes: it guessed column names
before opening the files, one fix silently lost rows after an unclosed quote, one drug name was wrong, and one privacy
test proved nothing. All were fixed. The full list, with what I changed or rejected, is in [AI_LOG.md](AI_LOG.md).
