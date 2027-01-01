# The history as data

`mlsk history` shows what changed on the server, `mlsk people history` what happened with the people and their accounts. With `--json` both
give the same to another program, for example to a web page:

```
mlsk history --json
mlsk people history --json
mlsk people history "Ana Example" --json
```

The answer is one object. The newest entry is the last one.

```json
{
  "version": 1,
  "server": {"name": "office", "domain": "example.com"},
  "journal": "changes",
  "entries": [
    {
      "version": 1,
      "id": "5f0c2b7d9e3a4416",
      "time": "2026-12-28T08:15:00Z",
      "event": "service.updated",
      "actor": {"type": "program", "name": "Telegram"},
      "subject": {"type": "service", "id": "vaultwarden", "name": "Vaultwarden"},
      "data": {"before": "1.37.5", "to": "1.38.0", "part": ""},
      "result": "done",
      "text": "Vaultwarden was updated to 1.38.0"
    }
  ]
}
```

| Field | What it is |
|---|---|
| `id` | Different for every entry and never changes. Use it to see what you have already. |
| `time` | UTC. Show it in the time zone of the reader. |
| `event` | What happened, from the list below. It stays the same when the sentence gets other words. |
| `actor` | Who did it. `type` is `person` (signed in to the server), `program` (Telegram, What's Up Docker) or `server` (a timer). |
| `subject` | What it is about. `id` stays the same when the name changes, so everything about one person or service can be put together. |
| `data` | The details, different for every event. |
| `result` | `done` or `failed`. |
| `text` | The sentence in English, ready to show. In the history of people it goes after the name of the subject. |

For a web page:

- Show `time`, `actor.name`, `subject.name` and `text`. For another language, write your own sentence for every `event` with `data`.
- Names come from people. Show every value as text, never as HTML.
- An unknown `event` or a new field can come with an update. Show its `text` and go on.
- The entries hold names of people. Show them only to those who take care of the server.

There are no passwords, keys, tokens or email addresses in the history, and nothing of what is in the files. Entries are only added. A restore
of an older backup keeps the newer entries. The files are `_lab/history-changes.jsonl` and `_lab/history-people.jsonl` in the folder of the
services, one entry in a line.

What somebody changes directly in Nextcloud, Paperless or another service is not here.

## Events

People, in `mlsk people history`: `person.added`, `person.removed`, `person.name`, `person.email`, `person.roles`, `person.groups`, `person.manages`,
`group.added`, `group.rights`, `group.renamed`, `group.removed`, `account.made`, `account.changed`, `account.failed`, `account.invited`, `account.confirmed`,
`account.closed`, `account.not_closed`, `account.back`, `files.given`, `files.deleted`.

Changes, in `mlsk history`: `server.installed`, `server.updated`, `server.restored`, `service.installed`, `service.removed`,
`service.updated`, `service.not_updated`, `service.restored`, `service.restore_undone`, `service.password`, `service.started`, `service.stopped`, `app.added`,
`app.started`, `app.removed`, `device.added`, `device.removed`, `computer.added`, `computer.removed`, `backup.destination_added`,
`backup.destination_changed`, `backup.destination_removed`, `backup.schedule`, `backup.copies`, `backup.key`, `setting.changed`,
`access.on`, `access.off`, `certificate.renewed`, `mail.on`, `mail.off`, `mail.devices_on`, `mail.devices_off`, `messages.device_added`,
`messages.device_removed`, `messages.passwords`, `telegram.connected`, `telegram.token`, `telegram.bot`, `telegram.actions`,
`telegram.danger`, `alarm.on`, `alarm.off`, `ssh.on`, `ssh.back`, `ssh.user_added`, `ssh.key_added`, `ssh.key_removed`, `ssh.user_removed`, `vault.signups_open`, `vault.signups_closed`, `vault.admin_on`, `vault.admin_off`,
`vault.push_on`, `vault.push_off`, `scanner.on`, `scanner.off`.
