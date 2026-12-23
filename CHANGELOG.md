# Changelog

All notable changes; the format follows [Keep a Changelog](https://keepachangelog.com/), versions follow SemVer.

## [Unreleased]

### Documentation
- Runbook `SLOMetricAbsent`: decide first whether the SLO's definition or the application's export is wrong; new
  case "no traffic" (a per-route counter is absent while nobody calls the route, e.g. after the workload left the
  request path: retire the SLO or restrict its `environments`), and keep the workload label when dropping matchers
  (without it a caller's own routes look like a rename). `docs/app-yaml.md`: the same note for `availability`.

### Fixed
- The "SLI absent" ticket read like a burn: Pyrra gives `SLOMetricAbsent` the SLO's summary ("… is burning its
  error budget") and runbook anchor, and the title showed only the SLO's name. The notification texts (en / zh / ja)
  now put "metric absent" in the title, replace the summary with "No data: … It is not burning its budget", and link
  the runbook's `SLOMetricAbsent` section. CI renders such an alert in every form a receiver uses.
- `ratio` SLOs whose `errors` and `total` are the same counter told apart by matchers: a missing error series raised
  nothing (Pyrra writes one absent rule per metric name and only watched `total`), although the documentation said
  it is "SLI absent" — a misspelt label read as zero errors for ever. The slo chart now adds `SLOMetricAbsent` for
  the `errors` selector in that case (`PrometheusRule <slo>-absent`, for 10m). Other SLOs render as before.
- `check` validates every key and value of an SLO (it only looked at the name, the objective and the SLI's required
  fields): unknown keys (`enviroments`, `windw`, a misspelt SLI field), `window`, `severities` (keys and values),
  `runbook`, metric names, `latency.threshold`, `age.max`, the probe's fields. `window: banana`, a made-up severity
  and `age.max: 1h30m` passed `check`; the last one then failed the chart in the cluster, stopping every SLO of the
  application. **Stricter**: a declaration with such a key or value is now refused.

### Changed
- **`age` SLOs burn when the metric disappears.** The freshness rule read the gauge directly: when it was no longer
  scraped — the exporter down, or the whole machine with the job on it, the commonest way a backup stops — the rule
  had no result, nothing burned, and only the "SLI absent" ticket was left. It now reads the last value seen within
  `max` + 1 day (`last_over_time`), so the age keeps growing and the SLO pages like a job that fails while its
  exporter answers; after `max` + 1 day without the metric "SLI absent" takes over. **Behaviour change**: a gauge
  that is unset on purpose while its value is unknown now burns — set `age: { …, absent: unknown }` to keep the old
  rule (examples/storefront's order-freshness does). `generate-experiments` writes its age experiment ("pods gone →
  SLI absent, no burn") only for `absent: unknown`; delete a generated one of an SLO you leave at the default.
- **A single failure no longer pages at low traffic**: `minFailures` (per SLO; chart default 2) for `availability`,
  `latency` and `ratio` SLOs — a burn alert of severity `page` needs at least that many failed events within its
  long window. One failed request of four in an hour was 25× the budget rate of a 99% objective and paged. Pyrra's
  alert of a page tier now carries `severity: page-candidate-<tier>` (notified to nobody) and a rule of the slo chart
  (`PrometheusRule <slo>-page`) fires `ErrorBudgetBurn` `severity: page` with the same `slo` / `long` / `short`
  labels once the failures are there: routing, inhibition, texts and experiments' `expect` are unchanged, the page
  comes at most one evaluation later. Tickets are not held back. `minFailures: 1` renders exactly as before.
- `platform-chaos-mesh` carries Argo CD's resources finalizer: turning `chaos-mesh` off for a cluster
  (`components.chaos-mesh.enabled: false`, top level or per cluster) deletes what it installed (daemon, controller,
  webhooks; the CRDs stay, inert: Argo CD does not track them). Application namespaces get
  `chaos-mesh.org/inject: enabled` only on clusters that run
  `chaos-mesh`; with it on (the default) the render differs only by the finalizer. Also released for 0.1.x as 0.1.6.

### Added
- **Rule behaviour tests** (`scripts/rule-tests.sh`, in `validate.sh` and CI): `platform/slo/rule-tests/webapp.yaml`
  is rendered without a cluster and `promtool test rules` runs scenarios against the generated rules — given these
  series, this alert fires at this minute and that one stays quiet (low traffic, freshness with the exporter alive
  / gone / never there). Seconds instead of a fault experiment's hours; every rule problem fixed adds a scenario.
- **Without Kubernetes**: `slo-platform render --standalone <app.yaml>… --out <dir> [--notify <file>]` renders
  declarations for a Prometheus that is not in a cluster (a machine, docker compose): plain Prometheus rule files
  (`rules/<app>-<env>.yaml`: what the slo chart and Pyrra's own `generate` make of the declaration — the rules a
  cluster gets), scrape configuration for the targets and the probes with the labels those rules select on
  (`scrape/<app>-<env>.yaml`: `namespace=<app>-<env>`, `job` / `instance` = the target's name), and Alertmanager's
  configuration with the texts (`alertmanager/`, from the root chart's `notify` template; secrets from files in
  `--secrets-dir`; `Watchdog` for `notify.deadman`). In this mode `targets[].address` is required and may be a host
  name, probes need `url`. New [docs/standalone.md](docs/standalone.md) and `examples/standalone` (a website under
  docker compose); CI renders the example and checks it with promtool and amtool. Needs helm and Pyrra (a binary, or
  docker / podman).
- app.yaml `components` may be left out (or empty) when the application has `slos`, `targets` or `alerts`: an
  application that deploys nothing and only observes something outside the cluster no longer needs an empty
  component to pass `check` (the ApplicationSet and `scripts/render.py` accept it too). Everything else renders as
  before.
- app.yaml `targets`: metrics endpoints outside the cluster (a machine, a VM, a device), scraped into the
  application's namespaces like its own pods — series carry `namespace=<app>-<env>`, `job` and `instance` = the
  target's name (never its address), so SLOs, notifications and dashboards treat them like any other metric. Rendered
  by the slo chart (`<name>-slo`, now also for an application with targets and no SLOs): a selector-less Service, a
  ServiceMonitor discovering through EndpointSlices, an EndpointSlice when `address` (IPv4) is given — leave it out to
  keep the address out of the repository and create the EndpointSlice from your secrets — and the alert
  `ExternalTargetDown` (`down.severity` default ticket, `none` drops it; `down.for`; `down.activeWhen`, a PromQL
  condition that limits it to the times the target should be up). `check` validates the targets. Applications
  without `targets` render exactly as before. Also released for 0.1.x as 0.1.7.
- app.yaml `alerts`: symptom alerts (events an error budget does not express: a run paused, no progress, a machine
  idle) as one PrometheusRule `<name>-alerts` per environment — `expr` with `$namespace` (required by `check`),
  `severity` (page / ticket / info), `for`, `summary`, `runbook`, `environments`, and `activeWhen`, a PromQL condition
  joined with `and on()` that limits the alert to the times it holds (time windows, experiment periods). Every alert
  carries `namespace=<app>-<env>`, so the routing and the texts apply as to any alert.
  Also released for 0.1.x as 0.1.7.
- platform.yaml `notify.routes`: extra receivers for the alerts of named applications (`applications` or exact
  `namespaces`, `severities` default page and ticket), any receiver type, with `continue` so the severity receivers
  still get them; after the platform's silencing, before the severity routes. Without `routes` the Alertmanager
  configuration is exactly as before. `scripts/notify-delivery.sh` checks the extra receiver end to end.
  Also released for 0.1.x as 0.1.7.
- `components.logging` (opt-in, external only), the same shape as `components.tracing`: `enabled` +
  `external.queryUrl` (and `external.endpoint`, the push API your collector uses, for reference) give
  platform-monitoring's Grafana a Loki datasource (uid `loki`, provisioning file `loki.yaml`). No Application, no
  Loki or collector of its own; without the key the render is exactly as before. Also released for 0.1.x as 0.1.5.
- `components.tracing` (opt-in, external only): `enabled` + `external.queryUrl` (and `external.endpoint`, the OTLP
  receiver your services export to, for reference) give platform-monitoring's Grafana a Tempo datasource (uid `tempo`,
  a provisioning file of its own, so `additionalDataSources` stay). No Application and no in-cluster Tempo; per
  cluster via `clusters.<name>.components.tracing`; off (or without the key) the render is exactly as before. `check`
  refuses `enabled` without `external.queryUrl`. `bin/slo-platform`'s built-in schema now also knows
  `clusters.<name>.components`. Also released for 0.1.x as 0.1.4.
- Per-cluster environments: `clusters.<name>.environments.exclude` (environment names no application runs on that
  cluster) and `clusters.<name>.applications.environments.<app>.exclude` (that application's). The ApplicationSet's
  environments list skips them on that cluster only; without the keys it renders exactly as before. app.yaml stays
  cluster-agnostic, promotions (repository files) are unaffected. `check` (environment names of the applications, no
  duplicates, no application left without an environment) and `scripts/render.py` follow it. Also released for 0.1.x
  as 0.1.3.
- `clusters.<name>.applications.exclude`: applications a cluster does not run (a small lab making room). The
  ApplicationSet's git generator gets `exclude: true` file entries for that cluster only; without the key it renders
  exactly as before. `check` and `scripts/render.py` follow it. Also released for 0.1.x as 0.1.2.

## [0.2.0] - 2026-11-21

### Changed
- `init` pins the newest release tag of the product checkout by default (was `main`).

### Fixed (found by a clean-room reproduction: a new user following the docs in another GitHub organisation)
- Quickstart: PyYAML on macOS (PEP 668: virtualenv or uv), the Grafana service name, committing experiment results,
  gh with SSH protocol.
- Bootstrap on an existing cluster: keep its kubeconfig in its own file (k3d example; `k3d cluster delete` rewrites
  ~/.kube/config unless KUBECONFIG points elsewhere), choosing runtime k3s, the `next` output carries --kubeconfig,
  removing the platform's workloads before destroy.
- sample-app-down's hypothesis names the probe SLO (its prediction always did).

### Notes
- P5: the reference installation (two k3s clusters, prod and lab) runs v0.1.1 from an existing GitOps repository
  (`instance.apps: "."`, extras, per-cluster components); switched in ~40 s per cluster with no resource recreated.

### Added
- `clusters.<name>.components`: per-cluster component settings, deep-merged over `components` (clusters differ).
- Generated fault experiments (P6): `scripts/generate-experiments.py` (and `slo-platform experiments generate|check`)
  writes `<app>/experiments/generated/<app>-<slo>-<env>.yaml` per SLO from `experiments/templates/<SLI type>.yaml`,
  when the pods to fail can be derived from app.yaml and the manifests (else: skipped, with the reason). probe: every
  pod behind the Service fails → fast-burn page within a bound from the objective; availability, latency, age, ratio,
  bool: the SLI's pods fail → `SLOMetricAbsent` (a generic fault cannot make an in-pod SLI count bad events). Never
  overwrites without `--force` nor a file without `generated:`; `--missing` for uncovered SLOs only; `--check` is the
  coverage gate (`scripts/validate.sh` runs it on the examples). The examples gain the four experiments their
  hand-written ones did not cover (sample-app hello-availability / hello-latency, storefront web-probe / api-latency).
- `experiment.py` checks an experiment's format before it runs (`check_format`: unknown fields refused, `generated:`
  allowed); the regression, scorecard and alert report read `experiments/generated/` too; reports of generated
  experiments go to `experiments/results/`.

## [0.1.0] - 2026-11-21

### Added
- An existing GitOps repository as an instance (P5), all optional with today's behaviour as the default:
  `instance.apps` (where `<app>/app.yaml` directories live; `.` = the repository root), `regression.experiments`
  (experiment directories of the daily regression and `check`), `clusters.<name>.extras` (Applications `extras-<name>`
  from the instance repository: your own components per cluster), `components.<component>` (`enabled: false` drops a
  platform component; `values` deep-merged into the Helm-sourced ones: maps merge, lists replace),
  `applications.namespaceLabels` / `namespaceAnnotations` and app.yaml `namespace: { labels, annotations }` (the
  platform's own labels and the chaos annotation always win). `check`, `scripts/render.py` (plain-manifest
  directories too) and `scripts/appdesc.py` follow them; CI renders `platform/root/ci/existing-repo.yaml` and the
  examples laid out that way.
- `docs/quickstart.md` (P4): from nothing to the first passing experiment on kind, with troubleshooting;
  `docs/runbook.md`: what to do per alert (ErrorBudgetBurn per SLI type, SLOMetricAbsent, the regression's tickets).
- `scripts/e2e.sh`: the template instantiated end to end on a throwaway kind cluster without GitHub (an in-cluster git
  server serves this checkout and an `init` instance; `bootstrap/tofu/kind`; every Application Synced + Healthy;
  `--experiment`: sample-app-down must PASS; diagnosis on failure). Workflow `e2e`: weekly, on `v*` tags (with the
  experiment), on pull requests that change it, on demand.
- Notifications (P3): `notify` in platform.yaml routes pages and tickets of prod clusters to receivers of Alertmanager's
  own integrations — Telegram, Slack, Discord, e-mail, ntfy (webhook with ntfy's JSON publishing), Pushover, Teams,
  Mattermost, webhook — plus a dead man's switch (`Watchdog` to an outside watcher). Texts in en / zh / ja. Secrets from
  the secrets file's `notify:` → Secret `monitoring/alertmanager-notify` (bootstrap) → Alertmanager's `*_file` fields.
  `check` warns about missing secret keys. CI: `amtool check-config` on every rendering, the configuration through
  kube-prometheus-stack, and a delivery test against local stand-ins (`scripts/notify-delivery.sh`).
- The instance model (P2): your repository holds `platform.yaml` (apiVersion slo-platform/v1) and `apps/`; the platform
  comes from this repository at `product.version`. Root chart `platform/root` (values = platform.yaml + `cluster`;
  roles prod / lab; self-managed root Application; time zones with their standard offset), replacing `apps/`.
- `bin/slo-platform`: `init` (instance repository, examples, optional age/SOPS; `.tofu/` and `.secrets/` owner-only),
  `check` (platform.yaml schema, app.yaml, experiments reference declared SLOs), `upgrade --version`.
- `bootstrap/tofu`: module (Argo CD, repository credentials, Grafana admin, generic Secrets, root Application) and the
  roots `kind` (labels lab nodes) and `cluster` (existing cluster, explicit context). `docs/configuration.md`.

### Changed
- Grafana's admin login comes from a Secret (no fixed default password); the daily regression only on lab clusters,
  cloning the product at its version and the instance's experiments.
- Platform components (P1): monitoring with default alert routing (only prod notifies, inhibition), Pyrra, the `slo`
  chart (6 SLI types, probe url/prober, per-namespace experiment-runner Role), blackbox, Chaos Mesh, `traffic` chart
  (k6 per app × environment from `app.yaml` `traffic`, real day aligned to the clock), daily experiment regression,
  cert-manager, Argo Rollouts, CloudNativePG; optional: Kyverno workload baseline, in-cluster object storage.
- ApplicationSet: every `examples/*/app.yaml` → Applications; namespaces labelled `slo-platform/app`, `slo-platform/env`.
- Examples: `sample-app` (canary releases), `storefront` (dependency chain, asynchronous pipeline, 8 SLOs).
- Experiment tooling: `experiment.py` (`--prometheus`, `--context`, runs on the same day append instead of
  overwriting), `experiment-regression.py` (node label `slo-platform/lab=true` instead of a cluster name),
  `scorecard.py`, `alert-report.py`; 14 example experiments; `scripts/test.sh`, `scripts/validate.sh`.
- Docs: `docs/app-yaml.md`, `docs/experiments.md`.
- Repository layout, license (Apache-2.0), contribution and security policies, CI skeleton, `platform.example.yaml`
  (configuration draft).
