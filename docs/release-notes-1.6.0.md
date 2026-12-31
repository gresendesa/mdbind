# MdBind 1.6.0

The dashboard shows the project as a whole: what is finished, what is missing, and how the files are linked.

Projects that already exist receive the new pages when the server is updated. Nothing changes in their files, and
no command, setting, or address changes.

## New in the dashboard

- **What points here:** the page of each record and document, and each decision and lesson, lists what points to it, and
  how: in a field, with a link, or in the text.
- **Overview:** how much is finished, created and finished by month, what is missing by priority and risk, what unlocks
  more work, what can start now, and the most cited records.
- **Finished:** what ended and what left the plan, from the newest to the oldest, with search, type, and month.
- **Map:** the files as points and the citations as lines, with zoom, search, and filters. It also works by keyboard, and has the
  same links in lists.

See the [guide to the dashboard](dashboard.md).

## Changed

- The first visit to a large project after a restart is faster: 6 seconds instead of 10, in a test with 5,000 records.
- Reading the metadata of a file is faster in every command that uses it, with the same result.

## Good to know

- Dates come from the history of the memory. When it does not tell the day in which a record ended, the page uses the date of its
  sprint and says "about".
- The map holds 600 files. In larger memories it starts with the most cited ones, and the search reaches the others.
- An adapter with a page named `overview`, `finished`, or `map` keeps its own page.
