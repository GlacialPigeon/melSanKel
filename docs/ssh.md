# Who can sign in to the server, as data

`mlsk ssh --json` tells another program whether the sign-in with SSH is safe and who can sign in:

```json
{
  "version": 1,
  "on": true,
  "trial": false,
  "users": [
    {
      "id": "s-1a2b3c4d",
      "name": "Ana Example",
      "account": "ana-example",
      "type": "admin",
      "last_sign_in": "2027-01-05T15:40:00Z",
      "keys": [{"kind": "ssh-ed25519", "fingerprint": "SHA256:..."}]
    }
  ]
}
```

| Field | What it is |
|---|---|
| `version` | Changes only when a field gets another meaning or goes away. A new field can come at any time. |
| `on` | Only keys open the server; passwords and root are off. |
| `trial` | It was just turned on and nobody confirmed it yet. Without an answer the old settings come back after 5 minutes. |
| `id` | Stays the same when somebody comes back later. |
| `type` | `admin` controls the whole server. Others can come. |
| `last_sign_in` | The last sign-in with SSH in UTC, or `null` when none was seen. |
| `keys` | The public keys of the person. The text beside a key is left out, because it can hold a name or an address. |

The command needs sudo and changes nothing.
