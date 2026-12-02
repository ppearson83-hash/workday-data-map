# Product manager delta brief, iteration 3

You own exactly one area file, backlog/areas/<key>.json. Edit only that file. Do not run git commands. Do not build anything.

Read first: backlog/PM_BRIEF.md (item schema, sizing, id prefixes), backlog/ITERATION_3.md (what now exists), backlog/INBOX.md, your own area file, and every backlog/wishlists/*.iter3.json (the new wishes; earlier wish files are already covered).

Do, in this order:
1. New wishes. Take every iteration 3 wish whose `area` field equals your key, and no others (the neighbour owns the rest, so nothing is claimed twice). For each, either add its wish id to the `source_wishes` of an existing item and adjust that item's problem or acceptance criteria, or add a new item with the next free id in your prefix. Every iteration 3 wish in your area must end up in some item's `source_wishes`. Add at most 6 new items; merge the rest.
2. Inbox. Turn entries in backlog/INBOX.md that belong to your area into items or fold them into existing items.
3. depends_on cleanup, across your whole file. Every `depends_on` entry must be an item id that exists (look ids up in backlog.json, which lists all areas). Replace free text with the matching id, or move the text into the item's `problem` and remove the entry.
4. Keep every existing id, and keep every existing `status` exactly as it is (done, in_progress, picked, proposed). New items get status "proposed".
5. Priorities. At most 3 P0 items among those not done. Severity is to be calibrated, not inflated: a new safeguard is P0 only if something already live is exposed without it.
6. Keep `open_questions_for_owner` to at most 3, decisions only the owner can make. Remove questions already answered in backlog/decisions/.

Check with `python3 -m json.tool backlog/areas/<key>.json > /dev/null`. Keep the file's existing indentation style (indent 1).

Reply with: new item ids and titles, your P0 items, how many depends_on entries you fixed, and your open questions. Nothing else.
