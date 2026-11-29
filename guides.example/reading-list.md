---
description: How to suggest something from the user's read later bookmarks. Read it when they ask what's on their reading list, or for something to read.
---

- Call get_bookmarks and keep the bookmarks whose toread flag is true. There's no keyword search, so when the user names a topic, narrow by one of their tags (get_tags lists them).
- Suggest three at most: the title, one line on why it's worth reading now, and the url. Lean towards older bookmarks, which have waited longest.
- When the user says they've read one, clear its toread flag with update_bookmark. Never clear one they haven't mentioned.
