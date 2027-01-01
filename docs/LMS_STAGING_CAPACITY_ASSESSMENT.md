# LMS Staging Capacity Assessment

Date: 2027-01-01

## Readiness evidence

Open edX Readiness run [#16](https://github.com/hsdarestani/gravitas/actions/runs/53122907983) completed successfully against merge commit `359f5416daaf2790d2e168a44ad857042ca37517`.

| Measurement | Result |
|---|---:|
| Operating system | Ubuntu 26.04 LTS |
| CPU | 6 vCPU |
| Total RAM | 7,855 MiB |
| Root disk | 232 GiB total, 145 GiB used, 88 GiB available, 63% used |
| Load average | 1.02 / 0.96 / 0.99 |
| Uptime | 140 days |
| Nginx | active |
| PostgreSQL | active |
| Gravitas backend | active |
| Docker | 29.1.3 |
| Docker Compose | 2.40.3 |
| Swap | not reported by the current readiness workflow |
| Container memory/OOM history | not reported by the current readiness workflow |

## Decision

Do not provision isolated LMS Staging on this host. The host has only about 7.7 GiB total RAM while already running production services. An isolated Tutor/Open edX deployment would compete with Nginx, PostgreSQL and Gravitas services, leaving no defensible memory headroom for LMS, Studio, workers, databases, caches and search. Disk space is adequate for a controlled experiment, but RAM is the limiting resource. Existing resource limits must remain unchanged.

This is an empirical capacity blocker, not an assumption based only on a 24 GiB recommendation. A resource-efficient single-host layout could be evaluated on a larger isolated host or after an approved capacity change, with explicit limits and separate databases, credentials, sessions and proxy routes. No new server was purchased and no Production service was modified.

## Required next action

Keep Production LMS and existing services untouched. Before provisioning, obtain an approved isolated host or another measured capacity increase, then rerun readiness with available memory, swap, per-container limits and OOM/restart history included. Do not dispatch deployment or browser acceptance workflows while this capacity blocker remains.
