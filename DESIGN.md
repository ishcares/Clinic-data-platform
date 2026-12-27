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

## Our own feature: the query auditor

Refusing small counts is not enough. "Aged 18 or over" gives 66 patients for the research question, and "aged 23 or over"
would give 65. Both counts are large, but together they reveal one patient. This is called a differencing attack. The
brief asked only for a written answer to it, and that is where the idea to build one came from.

The auditor saves the made-up IDs behind every answer. It compares each new group with the earlier ones and refuses the
question if they differ by 1 to 9 patients. It compares patients, not counts, because two unrelated groups can have
similar sizes.

Every refusal looks the same: "REFUSED", with no reason, because the reason is a clue. The hospital
can see the reasons with the `audit-log` command, which is not on the web, and decides what to tell a researcher who
asks.

A new run can use a new key, which changes every made-up ID. So the auditor does not copy its saved IDs to the new
database. It asks each earlier question again on the new data.

It does not stop everything. Three or more questions can still be combined, and someone who knows these rules can still
guess why a question was refused. A real system would also limit the number of questions per researcher and add small
random changes to the counts.

## Limits

- The private database is not anonymous. Gender, race, shifted dates and rare diagnoses remain, so researchers should
  only get counts, not the file. Anyone with the key and the real IDs can link patients again.
- Only `YYYY-MM-DD` dates are accepted. `03/04/2020` is rejected, because it could be March or April.
- Possible ranges are set only for HbA1c and glucose. A lab that is not in the reference list uses its most common unit.
- Brand names are translated only for the brands in this data. An unknown brand keeps its own name.
- Each record must fit on one line. A line break inside quotes stops the run with a message.
- The auditor keeps one memory for everyone, so one person's question can block another's. The memory survives a new
  pipeline run, but not deleting the output folder, so only the hospital should be able to do that.
- The commands have no logins. Anyone who can open the private database can read the log, so only the hospital should
  have that folder. The log also does not say who asked.
- 2,222 records dated after the patient's death are kept. Most are death certificates and yearly scores.

## Left out, and why

- **Logins for the web API:** it only listens on this computer. On a network, each researcher would need an account.
- **Lab results written as free text, such as ECG traces:** nobody can promise that free text has no identifying detail.
- **Why a medication stopped:** the files never say, so `stop_status` records only what is known.

## AI log

Claude Code wrote the code. I set the rules and approved the cleaning decisions. Main mistakes: it guessed column names
before opening the files, one fix silently lost rows after an unclosed quote, one drug name was wrong, and one privacy
test proved nothing. All were fixed. The full list, with what I changed or rejected, is in [AI_LOG.md](AI_LOG.md).
