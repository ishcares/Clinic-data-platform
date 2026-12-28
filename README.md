# Mini Clinical Data Platform

Turns raw patient records into one clean, private dataset that researchers can query with counts only.
Built for the Dumroo Hackathon, Problem 3.

**Research question:** how many patients aged 18 or over when they started metformin, with type 2 diabetes, had an
HbA1c above 5.7% on a later day? **Answer on the hackathon data: 66.**

## Why I built this

Hospitals hold data that could answer important health questions, but sharing it is slow, partly because nobody wants to
expose a patient. Researchers can wait months, sometimes years:

- At one children's hospital, the top barrier researchers named was the long wait before getting data (51%), followed by
  unclear access processes (46%). ([JMIR Medical Informatics, 2018](https://medinform.jmir.org/2018/2/e32/PDF))
- One UK study needed 39 documents and 2.5 years to get its data.
  ([IJPDS](https://centaur.reading.ac.uk/129739/1/ijpds-11-3000.pdf))
- Data-sharing agreements were the slowest step in one multi-site study: about 9 months.
  ([PMC7126421](https://pmc.ncbi.nlm.nih.gov/articles/PMC7126421))

Universities already use count-only tools (like i2b2) so researchers can check if a study is feasible without seeing
patient records. I built a small version of that idea, focused on what has to be exactly right: correct counts and patient
privacy.

## What I built

- **A pipeline you run with one command** that loads the four files, logs every rejected row with a reason, and normalises
  dates, drugs, units and duplicates.
- **The research answer: 66 patients**, worked out three ways (the pipeline, separate SQL and plain Python). I also checked
  two patients by hand.
- **Privacy:** names, addresses and IDs replaced with stable HMAC-keyed IDs, plus date shifting. The answer stays 66 with
  different secret keys.
- **A count API and web page** that refuse any count under 10.
- **A query auditor (my own feature):** it remembers which patients were behind each answer and refuses a new question if,
  compared with an earlier one, it would reveal 1-9 patients. The brief said this didn't need to be coded; I built it
  because comparing answers is a real way to re-identify people in anonymised data. A refusal never says why, and the real
  reason is kept in a private owner-only log.
- **A feasibility funnel:** shows which rule loses the most patients, using rounded counts, so researchers can fix their
  study without exposing anyone.
- **Bad inputs handled:** wrong units, impossible dates, unknown patients, impossible ranges, a query that singles out one
  patient, and HTML injection shown as plain text.

## Design rule

AI helps people work faster. Plain code decides the numbers and the safety. There is no AI inside the counting, privacy or
auditor logic, because those must be exact and testable. (Claude Code wrote the code; I set the rules, made the decisions
and tested it. See [AI_LOG.md](AI_LOG.md).)

## What could be better (honest limits)

- The auditor compares pairs of questions. Someone combining three or more questions could still try to isolate a small
  group. A real system would add per-researcher query budgets or small random noise.
- The rounded funnel can still be pushed at rounding boundaries; the auditor guards those edges, but it isn't a formal
  privacy guarantee like differential privacy.
- No user accounts: a real deployment needs researcher login so audits are per person.
- Tested on synthetic data only, not a real hospital system.

## What's next: my goal is from months to about a week

Often the slowest part of getting data isn't the data, it's paperwork and back-and-forth. This tool is aimed at the first
wait: "Is my study possible?" is answered in seconds. Next, I'd generate a ready-made, pre-checked request for the hospital
(the cohort definition, the feasibility result and the data needed), with status tracking. Ethics and legal approval still
happen, because they protect patients, but I think a complete request could make the review much faster. That is a goal, not
something I have measured. I left this out because it's a workflow that needs a real hospital to validate, not a
correctness or privacy problem.

## Setup

You need Python 3.11 or newer. These commands are for PowerShell on Windows.

```powershell
git clone https://github.com/ishcares/Clinic-data-platform
cd Clinic-data-platform
python -m pip install -r requirements.txt
$env:CDP_SECRET_KEY = python -m cdp new-key
```

On Mac or Linux, the last line is `export CDP_SECRET_KEY=$(python -m cdp new-key)`.

The key turns real patient IDs into made-up ones. Keep it somewhere safe and never commit it: the same key always gives
the same made-up IDs, and a new key gives new ones.

## Run it

One command runs everything on any folder with the same four files:

```powershell
python -m cdp run --data "path\to\coherent-clinical-data-csv"
```

It takes about 15 seconds and writes three files to `output/`:

| File | What it holds |
|---|---|
| `private.duckdb` | The clean, private dataset |
| `rejected_rows.csv` | Every removed row: file, line number, rule and reason |
| `rule_report.csv` | How many rows each rule affected |

Every run ends with a trust report. Each line is tested on that run:

```
✅ Research answer: 66, same patients with a second secret key
✅ Leak scan: 0 of 22,111 real names, ID numbers and addresses found in the output
✅ Dates: 2,263,831 shifted by 1 to 365 days, and every one moves back to the real date
✅ Ages 90 and over: 45,411 grouped as 90+, 679 birth dates left out, 0 still visible
✅ Rejected rows: 1,249 logged with a reason, 0 dropped silently
✅ Two-question attack: the same question with age 23+ was refused
✅ Counts under 10: a question about a rare diagnosis was refused
```

`❌` means a check failed, and the run ends with an error. `➖` means this data has nothing to test it with. The attack runs
on a temporary copy, so it is not in the question log. Two of the numbers change a little with the secret key.

## Ask a new question

```powershell
python -m cdp count --diagnosis 44054006 --drug metformin --lab 4548-4 --above 5.7 --lab-timing after --min-age 18
```

Or start the web page and open <http://127.0.0.1:8000>. **Load example** fills in the research question:

```powershell
python -m cdp serve
```

The page uses the web API, which you can also try at <http://127.0.0.1:8000/docs>.
`GET /count?diagnosis=44054006&drug=metformin` returns `{"patients": 215}`. A refused question returns
`{"detail": "Refused"}`. Only your own computer can reach it.

A different question needs only different inputs. Patients with hypertension who took lisinopril and had a systolic blood
pressure above 140 (232 on the hackathon data):

```powershell
python -m cdp count --diagnosis 59621000 --drug lisinopril --lab 8480-6 --above 140
```

Leave out any option you don't need. You can also copy `questions/metformin_hba1c.toml`, change the settings and pass it
with `run --question`. Counts under 10 are refused. A refusal never says why, because the reason is a clue.

The start day is the first day of the drug or, if no drug is given, of the diagnosis. Age and lab timing are measured
from that day.

## Plan a study: where do patients drop off?

`funnel` takes the same options as `count` and shows how many patients are left after each rule. On the web page, use
**Show funnel**.

```powershell
python -m cdp funnel --diagnosis 44054006 --drug metformin --lab 4548-4 --above 5.7 --lab-timing after --min-age 18
```

```
Counts are rounded to the nearest 10
Diabetes (44054006)                                about 380
+ took metformin                                   about 220   (drop: about 160)  <- biggest drop
+ aged 18+ at start                                about 220   (drop: no change)
+ HbA1c % (4548-4) above 5.7 after the start day   about 70    (drop: about 150)
```

Use it to adjust the rules, then ask for the exact number once with `count`. Try different rules before you ask for an
exact count, because after it, funnels that differ by under 10 patients are refused.

## Summarise a group of patients

`profile` takes the same options as `count` and shows wide bands instead of one number:

```powershell
python -m cdp profile --diagnosis 44054006 --drug metformin --lab 4548-4 --above 5.7 --lab-timing after --min-age 18
```

```
PROFILE of 66 patients
Age on the start day
  18-39                 30
  40-59                 36
  60-79                  0
  80+                    0
Gender
  F                     27
  M                     39
Highest matching lab value after the start day
  5.8-6.4       suppressed
  6.5-7.9       suppressed
  8.0+          suppressed
Median years from the start day to the first matching lab test: 10.7
```

"Suppressed" means that the band has under 10 patients, or that its number would let you work out a small one. The lab
lines appear only with `--lab-timing after`. On the web it is `GET /profile`, also at <http://127.0.0.1:8000/docs>.

## See the two-question attack

Each of these questions looks harmless. The first has 66 matching patients and the second has 65, so together they would
reveal one patient who started metformin before the age of 23.

```powershell
python -m cdp count --diagnosis 44054006 --drug metformin --lab 4548-4 --above 5.7 --lab-timing after --min-age 18
python -m cdp count --diagnosis 44054006 --drug metformin --lab 4548-4 --above 5.7 --lab-timing after --min-age 23
```

The first is answered. The query auditor refuses the second, in either order, from the command line or the web. It
still remembers after a restart or a new pipeline run. For a demo, the data owner can clear its memory:

```powershell
python -m cdp audit-reset
```

It asks you to confirm, because a refused attack can work again afterwards. The reset is recorded in `audit-log`, the
older entries stay there, and it is not on the web. Never use it with real researchers.

## For the hospital: see why a question was refused

```powershell
python -m cdp audit-log
```

This lists every question, the decision and the real reason. It is not on the web. If a researcher asks why they were
refused, the hospital decides what to tell them.

## See the bad-input attacks

In `examples/bad_inputs`, 12 made-up patients truly match, and each bad row tries to change that number.

```powershell
python -m cdp run --data examples/bad_inputs --out output/bad
python -m cdp count --diagnosis 254637007 --out output/bad
python -m pytest
```

The first command answers 12 and logs 9 bad rows. The second asks about a diagnosis that only one patient has, and is
refused.

The tests also search every output for the names, addresses and ID numbers in `patients.csv`. The hackathon data is not in
this repo, so give its folder to include it in that search:

```powershell
$env:CDP_TEST_DATA = "path\to\coherent-clinical-data-csv"
python -m pytest tests/test_no_real_details.py
```

## Cleaning rules

Rows are from the hackathon data.

| Rule | Rows | Why |
|---|---|---|
| Remove exact repeated rows | 1,249 | Done before timestamps are cut, or 40 real same-day results would also go |
| Cut timestamps to the calendar date | 2,209,761 values | The day is kept as written, with no time zone change |
| Blank a stop date that is before the start date | 70 | The start date is still good, so the row stays with `stop_status` = `bad stop date` |
| Use generic drug names | 371,210 | `24 HR Metformin hydrochloride 500 MG...` becomes `metformin` |
| Correct mislabelled protein units | 12,773 | 60 to 80 is only possible in g/L, but the label says g/dL |
| Correct mislabelled globulin units | 12,773 | 2 to 4 is only possible in g/dL, but the label says g/L |
| Use one name for the same unit | 14,670 | For example `[iU]/L` and `U/L` |
| Leave normal blanks blank | 87,657 values | A blank stop or death date can be correct, and a guess would invent medical facts |
| Group ages 90 and over as 90+ | 45,411 | Such ages are rare enough to identify someone (HIPAA Safe Harbor). They are saved as 90 |
| Leave out birth dates that show an age of 90 or over | About 680 | Otherwise the age could be worked out. The exact number changes a little with the key, because the date shift does |
| Remove unreadable lines, impossible dates, unknown patients, records before birth, blank required values, text that names the patient, values that are not numbers, wrong units and impossible values | 0 | None in this data. The attacks above test most of them |

## Design details

[DESIGN.md](DESIGN.md) is the one-page version. This is the rest.

**Privacy**

- The output lists what to keep, not what to hide. The log of removed rows leaves out their content, because the log is
  an output too.
- Age is saved before dates are shifted, because a leap day can change it. Each run checks that the same patients match
  before and after.
- Ages of 90 and over are saved as 90 and the birth date is left out, so a question can ask for 90 or over but not 95 or
  over.
- The trust report checks its seven promises, not every possible leak.

**Auditor**

- After a new run it asks the earlier questions again, because a new key changes every made-up ID.
- Every funnel step and profile band is remembered, so they can cause refusals later. If the last rule of a funnel
  removes 1 to 9 patients, its exact count is refused.

**Funnel**

- Rounding lets researchers explore. Groups of 96 and 100 both show "about 100", so both are answered and nothing reveals
  the 4. Two exact counts that close would be refused.
- The auditor still refuses if the rounded numbers would differ (94 and 96 patients), or if an exact count is that close.
- Steps and drops of 1 to 9 are hidden. Other drops are worked out from the rounded counts on the screen, because
  rounding the real drop separately would be an extra clue.

**Profile**

- The group must pass the same checks as a count. The profile is calculated with a read-only database, and only the
  auditor's log is written.
- Bands of 1 to 9 patients are suppressed. Then the next smallest band is hidden too, until the hidden patients add up to
  at least 10. In the research question the lab bands hold 59, 5 and 2. Hiding only the small ones would still reveal a
  group of 7 (66 - 59), so all three are hidden.
- The auditor remembers every group that the visible bands reveal, alone or added together. Otherwise "40 or over" from a
  profile and a count of "39 or over" would reveal the patients aged exactly 39.

**Smaller limits**

- Someone who knows the rules can guess why a question was refused.
- A profile shows an empty band as 0, and a funnel tells "no change" from a small drop, while a count of 0 is refused.
- `audit-reset` or deleting the output folder clears the auditor's memory, so only the hospital should have that folder.
- Someone with the private database could still work out an age over 90, from "85 at the start" and a record 8 years
  later.
- It follows the 90+ rule of Safe Harbor, not all of Safe Harbor, which also removes exact dates.
- Lab bands are set only for HbA1c. Brand names are translated only for the brands in this data.
- 2,222 records dated after the patient's death are kept. Most are death certificates and yearly scores.

## Where things are

| File | Job |
|---|---|
| `cdp/ingest.py` | Loads the files and logs unreadable lines |
| `cdp/normalize.py`, `labs.py`, `drugs.py` | Cleaning rules |
| `cdp/rules.py` | Logs every removed row and counts every change |
| `cdp/privacy.py` | Made-up IDs and date shifting |
| `cdp/question.py` | Finds the patients who match a question |
| `cdp/guard.py` | Refuses counts under 10, and questions that reveal a small group when combined |
| `cdp/funnel.py` | The rounded steps of a funnel, and what to hide |
| `cdp/names.py` | Readable names for common codes |
| `cdp/profile.py` | The bands of a profile, and which ones to suppress |
| `cdp/api.py`, `page.html` | The web API and the web page |
| `cdp/database.py` | Opens the private database |
| `cdp/pipeline.py` | Runs the steps in order |
| `cdp/trust.py` | The checks in the trust report |
| `cdp/reference/` | Lab units, unit conversions, lab bands, code names and drug names |

See [DESIGN.md](DESIGN.md) for the one-page design and its limits, and [AI_LOG.md](AI_LOG.md) for how AI was used.

Data: Coherent Data Set, MITRE, CC BY 4.0. All patients are synthetic, and the data
is not in this repo.
