# Asking about the data itself

New note; older docs are untouched.

## What you can ask now
Besides "Average amount by region" style requests, the Ask bar answers questions about the file:

| Ask (many wordings work) | Answer comes from |
|---|---|
| How many rows / columns / rows and columns | profile |
| What columns do I have | profile |
| How many missing values; any duplicates | profile |
| Which columns can I remove / ignore | the Clean tab's suggestions (nothing is applied) |
| Tell me about `<column>`; what does `<column>` mean | profile of that column |
| Summarize my data; what is this data about | profile + findings |
| Is this data reliable | profile + findings |
| How did you calculate it; what logic do you use | the fixed method, plus the current checked status |
| Which column is most important | points to Predict and the correlation table; no column is picked |
| Who owns this data; where did it come from | says plainly that a CSV does not say, and gives file name and size |

An answer is recorded in the request history as kind `answer`. It changes nothing in the data and creates no new number: every figure is one the profile already checked.

## What it will not do
- It does not understand free sentences. A question that matches none of the above gets "unsupported" as before, now with **Did you mean:** chips: real requests built from the column names and verbs it found (each one is run through the planner and kept only if accepted).
- "Why" questions are still refused (the tool describes, it does not explain causes).
- It cannot know what a column *means* or who owns the file. Those are not in a CSV.

## "How this was calculated"
Every result card has a collapsible section: the plain-words recipe built from the result's own spec (which columns, which function, how groups are formed), the rule that empty cells are left out, and whether the independent check agreed.

## Not built
A free-text "About this data" note (owner, source, licence) that goes into the report was left out on request.
