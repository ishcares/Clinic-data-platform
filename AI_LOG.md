# AI log

AI tool: Claude Code. Each line says what really happened, including who noticed it.

## What the AI got wrong

- 27 Dec: It planned the pipeline around column names it had guessed (`patient_id`, `birth_date`).
  It found the real layout only when it opened the files, and dropped that plan.
- 27 Dec: It planned a query auditor that compares counts. Two unrelated groups can have the same count,
  so it changed its own plan to compare the actual patients.
- 27 Dec: It wrote a full draft of the pipeline in one go. The draft crashed on its first full run, at the
  lab-unit step (a rounding function was given the wrong number type).
- 27 Dec: It told me no pipeline code existed when that draft was already written, then corrected itself.
- 27 Dec: Its first ingestion code passed its own 6 tests, but an unclosed quote crashed the whole run. Its first
  fix was worse: the run finished, but the rows after the quote disappeared without being logged. The AI found
  both by attacking its own code. Now every line is counted, and the run stops if any line is lost.
- 27 Dec: Its brand-name table said Norinyl 1+50 contains ethinyl estradiol. It contains mestranol. The AI caught
  this when it read through every cleaned drug name.
- 27 Dec: It gave me commands to run without the folder change in them. I ran them from my Desktop, so pytest
  picked up my other projects. I noticed the wrong project name in the output.
- 27 Dec: It said that shifting dates could change someone's age because of leap days, but its test for this proved
  nothing: the test still passed when the bug was put back. It now uses a birthday where shifting does matter.
- 27 Dec: After adding the auditor, it crashed on a database made before the auditor existed. The AI had tested only
  new databases. It now asks for a new pipeline run.
- 28 Dec: While testing the page, I saw a refusal next to the example question. It was the answer to my previous question,
  which the page had left on the screen. The page now clears an old answer when the question changes.
- 28 Dec: While testing, I clicked "Load example" and saw nothing happen, because the boxes already had the same values.
  The page now says what it loaded and what to click next.

## What I changed or rejected

- 27 Dec: I stopped the "build everything at once" approach. The new rule is a plan first, then one step at a
  time, each with my approval.
- 27 Dec: I asked for the drug, diagnosis, lab code and threshold to be inputs instead of fixed in the code.
- 27 Dec: I wanted bad data to be reported as a clear error, not hidden in a log file. So each run prints a
  warning with the file, line and reason.
- 27 Dec: I approved three cleaning rules: remove exact copies before cutting timestamps, keep medications whose
  stop date is before their start date, and correct lab units that are clearly mislabelled.
- 27 Dec: I wanted the data to say what happened when a medication ended, for example that the patient was healed.
  The files never give a reason, so we settled on a `stop_status` column: stopped, no stop date or bad stop date.
- 27 Dec: I held back the AI's extra ideas until the required steps are finished and pushed, and moved the unit
  finding into the normal rules report instead of making it a separate feature.
- 27 Dec: Before going further, I asked for the patient count after each condition: 382 with diabetes, 215 also on
  metformin, 215 aged 18 or over, 66 with a high HbA1c on a later day. The AI pulled out the records of two patients,
  and I decided by hand whether each one counts and which test decides it. Both matched the pipeline.
- 27 Dec: The AI had left out a web API and pointed out that judges may expect one. I decided to add it before the
  auditor.
- 27 Dec: The AI's refusals said which rule the question had broken. I decided that people should see only a plain
  refusal. The reason now stays in the private log.
- 27 Dec: I decided that the hospital gets a command that shows the log, and that the hospital decides what to tell a
  researcher who was refused.
- 27 Dec: My test checklist asked if the attack works after a restart. It did not, but the AI found that a new pipeline
  run cleared the memory, and the attack was then answered with 65. I had this fixed instead of listed as a limit.
- 27 Dec: I asked for a simple web page, where the list of questions stays in the browser and the hospital's log is not
  shown.
- 27 Dec: I wrote the rules for version 2, the cohort profile: the bands, the suppression, and that the auditor must
  check it like any other question.
- 27 Dec: I asked for names next to the codes, a "Load example" button and plain English messages on the web page.
- 27 Dec: I designed the feasibility funnel to help researchers, with rounded counts, a friendly refusal and the biggest
  drop marked.
- 28 Dec: I asked for an `audit-reset` command for demos that is recorded in the log and never on the web, and for a clear
  message when "above" is not smaller than "below".

## Where the AI helped

- 27 Dec: It profiled all 1.9 million rows before the cleaning rules were settled.
- 27 Dec: It worked out the research answer from the raw files in two ways, SQL and plain Python.
  Both gave 66.
- 27 Dec: It noticed that 12,773 protein results and 12,773 globulin results carry the wrong unit label.
- 27 Dec: It checked the cleaned data with separate plain Python: all 161,073 patient and start-date pairs had the
  same age, and the same 1,249 repeated lines were found.
- 27 Dec: It searched the full private output for every real name, address and ID number, and found none.
- 27 Dec: It tested the tests by planting 14 bugs in copies of the code. 13 were caught at first, and all 14 after
  the leap-day test was fixed.
- 27 Dec: It built the bad-input folder so that each accepted bad row would raise the answer. A simple count gives
  19. The pipeline gives the correct 12.
- 27 Dec: It searched the real data for a two-question attack and found one in our own research question: changing the
  minimum age from 18 to 23 changes the count from 66 to 65. The auditor now refuses the second question.
- 27 Dec: It planted 8 more bugs in the auditor and the web API. The tests caught all 8.
- 27 Dec: It found a gap in my suppression rule. I had asked to hide one more band only if exactly one was suppressed. The
  real lab bands are 59, 5 and 2, so two are suppressed, but 66 - 59 still reveals a group of 7. It now hides bands until
  the hidden patients add up to at least 10.
- 27 Dec: It noticed that the bands of a profile can be combined with a later count, so the auditor remembers them too.
- 27 Dec: It planted 12 bugs in the profile and the auditor. The tests caught 10 at first, and all 12 after two tests were
  added.
- 27 Dec: It checked my funnel rules against the real counts before building. My example marked HbA1c as the biggest drop,
  but metformin loses more (167 against 149). My rule for 96 and 100 patients also clashed with the auditor, so the
  auditor now compares two rounded answers by the number they show.
- 27 Dec: It planted 12 bugs in the funnel. The tests caught 9 at first, and all 12 after more tests were added.
- 28 Dec: I asked for a gap check against the brief. It put a made-up SSN in the code column of a condition and a lab
  test, and the SSN reached the output, because only descriptions were checked. Every copied text column is checked now.
- 28 Dec: It also found that no test covered death dates or the stop dates of conditions. The code shifted them correctly,
  and there is a test for every date column now.
- 28 Dec: It pointed out that ages of 90 and over were still exact, which HIPAA Safe Harbor does not allow. I decided to
  group them as 90+. It then found that an age and a later record can still show such an age, which is listed as a limit.
- 28 Dec: I asked for a trust report at the end of every run. It made each line a real check, and tested the report itself
  by breaking each promise on purpose to see that its line fails.
- 28 Dec: I asked it to record the demo video. A script it wrote runs the real commands and clicks the real web page. The
  captions follow a scene plan I gave it, and only the waiting time for commands is cut.
