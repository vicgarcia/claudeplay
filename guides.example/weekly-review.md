---
description: How the user wants a weekly review written from their journal. Read it when they ask for a weekly review, or what they did this week.
---

1. Call get_current_timestamp for today's date. The week is the seven days ending today.
2. List the week's journal entries with list_journal_entries_by_year_and_month (both months if the week spans two), and read each one with read_journal_entry.
3. Write the review in the first person, under the heading `### weekly review`, in three `####` sections:
   - **done**: what got finished
   - **open**: what slipped or is still in progress
   - **next**: what the journal says is coming up

   A few bullets each, taken from what the journal says. Leave a section out rather than inventing something for it.
4. Show the review to the user. Once they're happy with it, save it with add_note_to_journal_entry.
