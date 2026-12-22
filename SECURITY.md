# Security

## Report a problem

Please report security problems in private, not in a public issue: open [Report a vulnerability](https://github.com/astijusar/kcal/security/advisories/new) on GitHub. Only the maintainer can read it.

Say which version you run (it is at the bottom of the Goal page), how kcal is set up (password, proxy, Tailscale), and what you did to see the problem. Please leave out your real log, password and keys.

kcal is a small project, so an answer can take some days.

## Which versions get fixes

Only the newest release. To update, run `docker compose pull && docker compose up -d`.

## What counts

For example: reading or changing a log without the password, getting past the limit on wrong passwords, a web page that uses kcal through your browser, or an API key that shows up where it shouldn't.

These are known and described in the [README](README.md#staying-safe): with no password set, everyone who can reach kcal can use it, and without HTTPS, others on the network can read along.
