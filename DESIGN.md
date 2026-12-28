# Design

```
4 CSV files -> load as text -> clean -> made-up IDs + shifted dates -> private.duckdb -> counts and profiles
               (in memory)     (in memory)                              (on disk)
```

- **Real names and IDs are never saved.** Raw data stays in memory. The output lists what to keep, not what to hide.
- **Nothing disappears silently.** Every removed row is logged with its file, line, rule and reason, but not its
  content, because the log is an output too.
- **Made-up IDs use HMAC with a secret key.** With a plain hash, anyone who knows a real ID could hash it and find the
  patient.
- **Dates move back 1 to 365 days, the same for all of a patient's dates.** Age is saved first, because a leap day can
  change it. Each run checks that the same patients match before and after.
- **Ages 90 and over are grouped as 90+**, as in HIPAA Safe Harbor, because very old people are easy to recognise. Their
  age is saved as 90 and their birth date is left out, so a question can ask for 90 or over but not 95 or over.
- **Every run ends with a trust report** that tests the finished output: it searches for real names and IDs, moves every
  date back, uses a second key, and tries a two-question attack. It checks these seven promises, not every possible leak.
- **A question is a settings file.** Drug, diagnosis, lab, limits, age and timing can change without new code.

## Our own feature: the query auditor

"Aged 18 or over" gives 66 patients for the research question, and "aged 23 or over" would give 65. Both counts are
large, but together they reveal one patient. The brief asked only for a written answer to this attack, and that is where
the idea to build one came from.

The auditor remembers the group behind every answer and refuses a question if its group differs from an earlier one by 1
to 9 patients. It compares patients, not counts, because unrelated groups can have similar sizes. After a new run it asks
the earlier questions again, because a new key changes every made-up ID.

A refusal never says why, because the reason is a clue. The hospital sees the reasons with `audit-log`, which is not on
the web, and decides what to tell a researcher.

## Feasibility funnel

A researcher planning a study needs to know "is it enough?", not an exact number. `funnel` shows the count after each
rule, rounded to the nearest 10, and marks the biggest drop. Exact counts are only for the final question.

- Rounding lets researchers explore. Groups of 96 and 100 both show "about 100", so both are answered and nothing reveals
  the 4. Two exact counts that close would be refused.
- The auditor still refuses if the rounded numbers would differ (94 and 96 patients), or if an exact count is that close.
- Steps and drops of 1 to 9 are hidden. Other drops are worked out from the rounded counts on the screen, because
  rounding the real drop separately would be an extra clue.

## Cohort profile

`profile` summarises a group in wide bands: age, gender and highest lab value, plus the median years to the first
matching lab test.

- The group must pass the same checks as a count.
- Bands of 1 to 9 patients are suppressed. Then the next smallest band is hidden too, until the hidden patients add up to
  at least 10. In the research question the lab bands hold 59, 5 and 2. Hiding only the small ones would still reveal a
  group of 7 (66 - 59), so all three are hidden.
- The auditor remembers every group that the visible bands reveal, alone or added together. Otherwise "40 or over" from a
  profile and a count of "39 or over" would reveal the patients aged exactly 39.
- The profile is calculated with a read-only database. Only the auditor's log is written.

## Limits

- Three or more questions can still be combined, and someone who knows the rules can guess why a question was refused. A
  real system would also limit questions per researcher and add small random changes.
- A profile shows an empty band as 0, and a funnel tells "no change" from a small drop, while a count of 0 is refused.
- Every funnel step and profile band is remembered, so they can cause refusals later. If the last rule of a funnel removes
  1 to 9 patients, its exact count is refused.
- Everyone shares one auditor memory. `audit-reset` (for demos, and logged) or deleting the output folder clears it. There are no logins, and the log does not
  say who asked. So only the hospital should have that folder.
- The private database is not anonymous: gender, race, shifted dates and rare diagnoses remain. Someone with the file could
  still work out an age over 90, from "85 at the start" and a record 8 years later. Researchers should get answers, not
  the file.
- It follows the 90+ rule of Safe Harbor, not all of Safe Harbor, which also removes exact dates.
- Only `YYYY-MM-DD` dates are accepted. Possible ranges are set only for HbA1c and glucose, and lab bands only for HbA1c.
  Brand names are translated only for the brands in this data.
- 2,222 records dated after the patient's death are kept. Most are death certificates and yearly scores.

## Left out, and why

- **Logins:** the web page only listens on this computer. On a network, each researcher would need an account.
- **Free-text lab results, such as ECG traces:** nobody can promise that free text has no identifying detail.
- **Why a medication stopped:** the files never say, so `stop_status` records only what is known.

## AI log

Claude Code wrote the code. I set the rules and approved the cleaning decisions. Main mistakes: it guessed column names
before opening the files, one fix silently lost rows, one drug name was wrong, and one privacy test proved nothing. All
were fixed. The full list, with what I changed or rejected, is in [AI_LOG.md](AI_LOG.md).
