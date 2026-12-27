
### Staging Annotation worker, 2026-12-27

52086216897 rejected a 0644 SSH key. 52087696097 used regex syntax inside
test. 52088113272 and 52088626192 returned 1 without step diagnostics.
The latter searched for a literal $service in a single-quoted regex.
A runner may cd after startup, so the unit WorkingDirectory does not prove
which source is running. Keep maintenance outside browser acceptance.
See ops/staging/annotation-worker for local regression tests and live checks.
