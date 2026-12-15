# Ticket commands

The first create initializes the project. New IDs have seven hexadecimal
characters. An exact match wins. Otherwise supply a unique prefix.

```bash
kd tk create --type epic "Search"
kd tk create --parent <epic> "Index documents"
kd tk create --backlog "Try another ranking model"
kd tk ls --parent <epic> --closed
kd tk ls --ready
kd tk ls --blocked
kd tk pull <id>
kd tk start <id>
kd tk current --id
kd tk find <id>
kd tk show <id>
kd tk defer <id> --reason "Waiting for new data"
```

A ticket keeps the same path throughout its life. Start changes your focus
without taking a ticket away from anyone. Use a distinct `KD_CONTEXT` per
Hand if your host supplies no session identity. After a restart, use
`kd status` to find active projects and `kd tk start <id>` to resume one.

Use `kd tk log <id>` with stdin for arbitrary Markdown or shell commands.

```bash
kd tk log <id> <<'NOTE'
Verified the index on a small export. Next run the full import.
NOTE
kd tk close <id> --reason "Verified on the full export"
kd tk reopen <id>
```

Use `kd tk close --help` for alternate resolutions and required evidence.
Keep the ticket body useful without having to replay the log.
