# Design

```
4 CSV files -> load as text -> clean -> made-up IDs + shifted dates -> private.duckdb -> safe answers only
```

- **Nothing disappears silently.** Every removed row is logged with its file, line, rule and reason.
- **Real names and IDs are never saved.** Raw data stays in memory. Made-up IDs use HMAC with a secret key, because
  anyone who knows a real ID could repeat a plain hash and find the patient.
- **Dates move back 1 to 365 days**, by the same amount for all of a patient's dates, so the order and gaps stay true.
- **Ages 90 and over are grouped as 90+**, as in HIPAA Safe Harbor, because very old people are easy to recognise.
- **A question is a set of inputs, not code.** Drug, diagnosis, lab, limits, age and timing can all change.
- **Every run ends with a trust report** that tests its own output, for example by searching it for real names.

## My own feature: the query auditor

Refusing counts under 10 is not enough. "Aged 18 or over" gives 66 patients for the research question, and "aged 23 or
over" would give 65. Both look safe, but together they reveal one patient. The brief asked for a written answer to this
attack, and that is where the idea to build one came from.

The auditor remembers which patients were behind every answer. It refuses a new question if its group differs from an
earlier one by 1 to 9 patients. It compares patients, not counts, because unrelated groups can have similar sizes. A
refusal never says why, because the reason is a clue. Only the hospital can see it, in `audit-log`.

Researchers can still explore: `funnel` shows how many patients each rule leaves, rounded to the nearest 10, and
`profile` shows wide bands. The auditor checks both.

## Limits

- Someone could combine three or more questions. A real system would also limit questions per researcher and add small
  random changes to counts.
- There are no logins, so everyone shares one auditor memory, and the log does not say who asked.
- The private database is not anonymous: gender, race, shifted dates and rare diagnoses remain. Researchers should get
  answers, not the file.
- It was tested on synthetic data only. Dates must be `YYYY-MM-DD`, and possible ranges are set only for HbA1c and
  glucose.

## Left out, and why

- **Logins:** the web page can only be opened on this computer. On a network, each researcher would need an account.
- **Free-text lab results:** nobody can promise that free text has no identifying detail.
- **Why a medication stopped:** the files never say, so I did not guess.

## AI log

Claude Code wrote the code. I set the rules, made the decisions and tested it. Its main mistakes: it guessed column names
before opening the files, one fix silently lost rows, one drug name was wrong, and one privacy test proved nothing. All
were fixed. The full list, with what I changed or rejected, is in [AI_LOG.md](AI_LOG.md). More detail on each design
choice is in the [README](README.md#design-details).
