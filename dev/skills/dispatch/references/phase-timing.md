# Phase timing

Read `collect` → `timing` or `dispatch.py timing <receipt>`. Report the observed intervals.
Startup ends at confirmed delivery, implementation ends at the first review launch, and
review and CI may overlap. Restart measures confirmed close to replacement launch.
Match review and CI attempts to the final head. An outcome with `-unverified` did not
confirm its head, and `no-checks` is not a passed check. Missing measurements are
`null` in JSON and `?` in the brief display.

Set `DISPATCH_TIMING_RUN` to the receipt for `ci-wait.sh`. Pass `--dispatch-run <receipt>`
to `merge-and-cleanup.sh`. For an independently confirmed merge, record
`dispatch.py timing <receipt> merged <confirmed feature head>`. If collection reports a
different live head, refresh the child's report before closing.
