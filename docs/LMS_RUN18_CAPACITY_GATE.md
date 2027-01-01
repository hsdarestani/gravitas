# LMS Run 18 Capacity Gate

Date: 2027-01-01

## Updated evidence

Open edX Readiness run [#18](https://github.com/hsdarestani/gravitas/actions/runs/53132340652) completed successfully from main at `5b0b1cb07d96dc0c298f2374dc4c6a2584db35dd`.

- Total RAM: 7,854.9 MiB
- Available RAM at start: 3,777.3 MiB
- Free RAM at start: 191.6 MiB
- Swap: 16,384 MiB total, 8,249 MiB used at start and 8,369 MiB used after the sample
- Memory pressure: avg300 0.03 for both some and full PSI
- Recent kernel OOM events: 0 in seven days
- Load average: 0.81 / 0.91 / 0.97
- Disk: 88 GiB available of 232 GiB
- Existing Open edX container peaks included 1,708 MiB for LMS worker, 1,093.7 MiB for CMS, 1,220.9 MiB for CMS worker, 706.7 MiB for Meilisearch and 950.2 MiB for LMS. Existing Open edX containers have `memory.max=max`.
- Existing Open edX swap at the sample included 1,251.1 MiB for LMS worker, 776.5 MiB for LMS, 1,491.0 MiB for CMS worker and 735.3 MiB for CMS.
- The 30-second passive paging sample recorded repeated swap-in and swap-out activity, including `si/so` values of 202/5046, 233/6848 and 86/5187 pages per interval. CPU idle fell to 57% at one sample.
- After the sample, available RAM was 4,094 MiB and swap used was 8,369 MiB. This remains a point-in-time state and does not establish spare capacity.

## Decision

Do not start an additional isolated LMS Staging stack on this host. The host is already paging heavily, swap use increased during the sample, and the existing Open edX services have no cgroup memory ceilings. Swap is not counted as physical capacity. Starting a duplicate Tutor stack with separate databases, search, caches, workers and Studio would add unbounded peak demand and could destabilize existing services.

No Production service, volume, database, DNS route, TLS certificate or SSO configuration was changed. No start, stop or deployment operation was attempted.

## Gate to resume

An approved physical-memory increase or isolated host is required before provisioning. Any future start workflow must reserve physical RAM, enforce explicit per-service memory and CPU limits, verify swap pressure is quiescent, and automatically abort before startup when thresholds are exceeded.
