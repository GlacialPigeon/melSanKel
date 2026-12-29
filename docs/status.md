# The state of the server as data

`mlsk status` shows on one page how the server is. With `--json` it gives the same to another program, for example to a monitoring tool:

```
mlsk status --json
```

The answer is one object:

```json
{
  "version": 1,
  "time": "2026-12-28T08:15:00Z",
  "melsankel": "0.9.0",
  "services": [
    {"id": "vaultwarden", "state": "running"},
    {"id": "paperless", "state": "stopped"}
  ],
  "disks": [
    {"id": "system", "used_percent": 71, "free_bytes": 30386892800, "full_in_days": 7}
  ],
  "backup": {
    "made": "2026-12-28T02:00:00Z",
    "checked": "2026-12-27T02:00:00Z",
    "whole": true,
    "opened": "2026-12-14T10:20:00Z",
    "destinations": [
      {"id": "local", "made": "2026-12-28T02:00:00Z", "result": "done"},
      {"id": "samba", "made": "2026-12-28T02:00:00Z", "result": "done"}
    ],
    "left_out": []
  },
  "updates": 2,
  "checks": "2026-12-28T08:11:00Z",
  "alerts": [
    {"id": "certificate", "level": "warning", "since": "2026-12-27T21:05:00Z"}
  ]
}
```

| Field | What it is |
|---|---|
| `version` | Changes only when a field gets another meaning or goes away. A new field can come at any time. |
| `time` | When this was looked at. Every time is UTC. |
| `melsankel` | The version of melSanKel. |
| `services` | `state` is `running`, `starting`, `unhealthy`, `stopped` or `unknown`. |
| `disks` | `system`, `data` when the services have a disk of their own, and `backup` when the local folder of the backups has one. `full_in_days` is `null` when the disk does not grow, before there are three full days to compare, and always for `backup`. |
| `backup` | Three different things: `made` is the newest backup, `checked` is when the copies were last read back and `whole` whether they were in order, `opened` is when a backup was last opened with the recovery key. Each is `null` when it never happened. |
| `destinations` | Where the backups go. `made` is the newest one there, `result` is how the last backup went: `done`, `failed`, or `null` when there was none yet. Empty means that no backups are set up. |
| `left_out` | The services that could not be copied into the last backup. |
| `updates` | How many updates wait, or `null` when that is not known now. |
| `checks` | When the checks of the server last ran. They run every five minutes. When this is old, `alerts` is old too. |
| `alerts` | What these checks found (`mlsk watch`). `level` is `warning` or `critical`. |

There is no domain, no address, no name of the server or of a person, and no password here. A program that asks more than one server has to
know itself whose answer it is.

The command needs the same account as the other commands, and it changes nothing. It asks Docker about every service, so a few minutes
between two questions are enough.
