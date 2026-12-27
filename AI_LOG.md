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

## What I changed or rejected

- 27 Dec: I stopped the "build everything at once" approach. The new rule is a plan first, then one step at a
  time, each with my approval.
- 27 Dec: I asked for the drug, diagnosis, lab code and threshold to be inputs instead of fixed in the code.
- 27 Dec: I wanted bad data to be reported as a clear error, not hidden in a log file. So each run prints a
  warning with the file, line and reason.

## Where the AI helped

- 27 Dec: It profiled all 1.9 million rows before the cleaning rules were settled.
- 27 Dec: It worked out the research answer from the raw files in two ways, SQL and plain Python.
  Both gave 66.
