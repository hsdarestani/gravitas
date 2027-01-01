# LMS Staging Memory Budget Assessment

Date: 2027-01-01

## Evidence

Enhanced Open edX Readiness run [#17](https://github.com/hsdarestani/gravitas/actions/runs/53125078814) completed successfully against main. The report measured:

| Item | Measurement |
|---|---:|
| CPU | 6 vCPU |
| Total RAM | 7,855 MiB |
| Available RAM | 3,593.7 MiB |
| Free RAM | 480.8 MiB |
| Used RAM | 4,261 MiB |
| Total swap | 16,384 MiB |
| Used swap | 8,008 MiB |
| Free swap | 8,375 MiB |
| Memory pressure | 0% recent PSI averages |
| Recent kernel OOM events | 0 in 7 days |
| Disk | 88 GiB available of 232 GiB |
| Load | 1.28 / 1.14 / 1.08 |
| Existing Open edX local working set | approximately 412 MiB across 11 containers |

The existing Open edX local containers have no explicit Docker memory limits. Existing measured working set is not a peak or a complete Tutor requirement. The host already has active Gravitas, Nextcloud, Forum, Readly and workspace services. Workspace staging PostgreSQL shows 12 historical restarts, although it is not OOM-killed.

## Safe budget decision

Do not start a second isolated LMS Staging stack on this host. Physical RAM headroom is insufficient to establish a safe budget. Only 480.8 MiB is immediately free, 3.59 GiB is reported as available including reclaimable cache, and 8.0 GiB of swap is already occupied. Swap is excluded from the budget. A duplicate Tutor stack would require multiple services, separate databases, caches, search and workers, and its peak memory is unmeasured. Starting it could displace existing services or increase swap pressure even if its initial working set appeared small.

This decision preserves Production and existing resource limits. No containers were started, stopped or reconfigured. The measured shortfall is the absence of defensible physical-memory headroom for a second isolated stack, not a claim that disk or CPU is unavailable.

## Required gate before provisioning

Provisioning may resume only after an approved capacity change creates enough physical-memory headroom for explicit per-service limits and rollback thresholds. Before any start operation, the workflow must calculate a reserved host headroom budget, validate all new service limits, confirm no Production volume or database is reused, and abort before startup if available RAM or swap pressure exceeds the configured threshold.

No DNS, TLS, SSO or browser acceptance changes were made because the isolated LMS services cannot safely be started on the current host.
