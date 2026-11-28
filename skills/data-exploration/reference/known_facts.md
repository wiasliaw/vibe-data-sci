# Known facts

Things the user already knows. When a finding of the exploration scan is the same as a fact here, it does not go on the candidate list; the reasons for picking or dropping findings in B3 are also appended here.

This is a format template. At the start of B1, copy it to `known_facts.md` in the project root, and after that edit only the copy in the project (the plugin folder is read-only while it runs).

## Facts the user already knows

One line each: `- <fact> (source: <the user's own words or a document>, <date>)`

- (example) Weekends have more orders than weekdays (source: the user's description in B1, 2026-11-26)

## Pick and drop log

After each B3, add a block:

```
### <date> exploration flow <flow id>
- Picked F03: <the finding in one sentence>. Reason: <the user's own words>. Created flow <child flow id>.
- Dropped F05: <the finding in one sentence>. Reason: <the user's own words>. Similar findings count as known from now on.
```
