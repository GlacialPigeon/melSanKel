# Security policy

melSanKel installs services on a home server and handles passwords, tokens and backups. A security
problem in it matters, so please report it privately.

## Supported versions

Only the newest release gets security fixes. Before 1.0.0 every release is a test release: update with
`mlsk self-update` and do not expect fixes for older ones.

## How to report a problem

Use GitHub's private report: open the **Security** tab of the repository and choose **Report a vulnerability**.
Please do not open a public issue for a security problem.

A good report says:

- the melSanKel version (`mlsk version`) and the system (Debian or Ubuntu, AMD64 or ARM64),
- what you did, what you expected and what happened,
- what an attacker could gain (a secret, a file, control of a service).

Do not put real passwords, tokens or the recovery key in a report. `mlsk report` hides secrets, but read
its output before you share it. This is a one-person project: you will get an answer as soon as possible,
without a promised time.

## What counts

- A secret that is written where others can read it (a file, a log, a message, a process list).
- A service that listens on an address that is reachable from outside the home network or Tailscale.
- A way to run commands as root or to change files outside what melSanKel owns.
- A backup that can be read or changed without the recovery key.

Advice such as "use a stronger password" or a problem in a service that melSanKel only installs (Pi-hole,
Nginx Proxy Manager and the others) belongs to that service, unless melSanKel configures it in an unsafe way.

## What melSanKel does by design

- No port is forwarded to the internet. Access is local or through Tailscale.
- Secrets live in files that only their owner can read (0600), never in the command line.
- The Telegram bot answers only the owner's private chat, and its actions are off until you turn them on.
- Backups are encrypted with a key that only you hold.
