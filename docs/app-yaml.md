# app.yaml reference

One `app.yaml` per application (`apps/<app>/app.yaml` in your instance repository — `<instance.apps>/<app>/app.yaml`
when platform.yaml names another directory, [configuration](configuration.md#an-existing-repository);
`examples/<app>/app.yaml` in this repository) is the one place an application is registered. The platform derives everything else from it (the
ApplicationSet of the root chart, [platform/root/files/applicationset.yaml](../platform/root/files/applicationset.yaml),
mirrored by [scripts/render.py](../scripts/render.py)):

| From | Argo CD Application | Source |
|---|---|---|
| each `components[]` × environment | `<component>-<env>` | the application's own manifests |
| `slos`, `targets` and / or `alerts` × environment | `<name>-slo-<env>` | chart [platform/slo](../platform/slo): Pyrra objectives, probes, targets outside the cluster, symptom alerts, the experiment runner's rights |
| `traffic` × environment (unless `trafficScale: 0`) | `<name>-traffic-<env>` | chart [platform/traffic](../platform/traffic): synthetic users |

Every cluster gets these Applications, unless platform.yaml leaves the application out of it
([`clusters.<name>.applications.exclude`](configuration.md#applications-per-cluster)) or some of its environments
([`clusters.<name>.environments`](configuration.md#environments-per-cluster)): app.yaml itself says nothing about
clusters.

Every Application of environment `<env>` deploys into the namespace **`<name>-<env>`**, which Argo CD creates with

- labels `slo-platform/app: <name>`, `slo-platform/env: <env>` (the optional admission policies select on them), and
  `slo-platform/image-signatures: required` when `signedImages: true`;
- the annotation `chaos-mesh.org/inject: enabled`: Chaos Mesh only injects faults into annotated namespaces;
- your own labels and annotations: platform.yaml `applications.namespaceLabels` / `namespaceAnnotations`, with this
  file's `namespace` over them ([below](#namespace)).

```yaml
name: shop                       # namespaces shop-dev, shop-prod, …
signedImages: true               # optional: label for an image-signature policy (later)
private: true                    # optional: images need pull credentials; instances without them may leave it out
namespace:                       # optional: metadata of every namespace of this application (below)
  labels: { example.com/image-signatures: required }
environments:
  - { name: dev, trafficScale: 0.3 }
  - name: prod
    promotion: { from: dev, soak: 10m }     # promotions (scripts) copy images from dev after a soak time
components:                      # how it is deployed: one Application <component>-<env> each
  - { name: shop, kustomize: deploy }       # deploy/<env>/kustomization.yaml
  - { name: shop-worker, helm: worker }     # worker/chart + worker/values-<env>.yaml
services:                        # released and promoted on their own
  - { name: web, image: ghcr.io/your-org/shop-web, component: shop }
ignoreDifferences:               # optional, passed to every Application (with RespectIgnoreDifferences)
  - { group: "", kind: Service, jqPathExpressions: ['.spec.selector["rollouts-pod-template-hash"]'] }
slos: [ … ]                      # below
targets: [ … ]                   # below: metrics endpoints outside the cluster
alerts: [ … ]                    # below: symptom alerts (events, not error budgets)
traffic: { … }                   # below
```

`components` (and `services`) may be left out by an application that deploys nothing and only observes — a machine,
something outside the cluster: `slos`, `targets` and / or `alerts` alone still give it `<name>-slo-<env>`. Without a
cluster at all: [standalone.md](standalone.md).

Component names must be unique and must not end in `-slo` or `-traffic` together with the application's name
(`shop-slo`, `shop-traffic` are taken).

## namespace

`namespace.labels` / `namespace.annotations`: added to every namespace `<name>-<env>` of the application, merged over
platform.yaml's `applications.namespaceLabels` / `namespaceAnnotations` (a key in both: this file's value). The
platform's own always win and cannot be set here (`check` rejects them): `slo-platform/app`, `slo-platform/env`,
`slo-platform/image-signatures`, `chaos-mesh.org/inject`. Values are strings (quote `"true"`); label values follow
Kubernetes' rules (at most 63 characters of letters, digits, `-`, `_`, `.`).

```yaml
signedImages: true
namespace:
  labels: { example.com/image-signatures: required }   # what your own signature policy selects on
  annotations: { example.com/owner: team-a }
```

`signedImages: true` itself only adds `slo-platform/image-signatures: required` (for an image-signature policy the
product may ship later); a policy of your own that selects on another label gets that label here.

## slos

Each SLO is rendered once per environment (`environments: [prod]` limits it), as a Pyrra `ServiceLevelObjective` in
that environment's namespace: recording rules and multi-window burn-rate alerts. Every query gets
`namespace="<app>-<env>"`, so one declaration serves every environment.

Common fields: `name`, `objective` (percent), `description`, `window` (default `28d`), `runbook` (anchor in the
platform runbook; default `error-budget-burn`, `latency` for latency SLOs), `severities` (merged over fast / medium
burn = page, slow burn, long-term burn and absent SLI = ticket), `environments`, `minFailures`
([below](#low-traffic-minfailures)). Exactly one SLI type. `check` (and `render --standalone`) refuses keys it does
not know, here and inside the SLI, and values the chart cannot use — a `window` that is not one number and unit
(`28d`, `4w`), a severity other than `page` / `ticket` / `info`, an `age.max` like `1h30m` — so a typo fails on the
pull request instead of putting the SLO where it does not belong or stopping the application's SLOs in the cluster:

| Type | Fields | good / valid |
|---|---|---|
| `availability` | `metric`, `matchers`, `errors` | not `metric{errors}` among `metric` (a counter) |
| `latency` | `metric`, `matchers`, `threshold` | `metric_bucket{le=threshold}` among `metric_count` (a histogram) |
| `probe` | `service`, `port`, `path` — or `url`; optional `prober`, `module`, `interval` | `probe_success == 1` among the probes (blackbox exporter every 15s, from outside the pods) |
| `age` | `metric`, `matchers`, `max` (`90s`, `26h`, `7d`); optional `absent` (`stale` / `unknown`) | share of time the newest good result is at most `max` old |
| `ratio` | `errors: {metric, matchers}`, `total: {metric, matchers}` | not `errors` among `total` (two counters) |
| `bool` | `metric`, `matchers` | a 0/1 gauge made elsewhere (1 = good), e.g. `cnpg:wal_archive_keeps_up:bool` |

### Metric conventions the SLIs assume

- **The `namespace` label is the application's namespace.** Scrape with a `PodMonitor` / `ServiceMonitor` in the
  application's namespace (Prometheus picks up every one in the cluster) and do not let the application set a
  `namespace` label of its own.
- **`availability`**: one request counter (e.g. `http_requests_total`) with a label that tells a server error apart:
  `errors: 'code=~"5.."'` or `errors: 'result!="ok"'`. **Client errors (4xx) are valid, not bad**: the user made the
  mistake, not the service. Select one route or class of requests with `matchers` (`app="web", route="GET /"`), and
  keep route labels low-cardinality (the route template, not the URL). A route's series appear at its first request:
  a route that gets no traffic (or none since the last restart) is "SLI absent", a ticket — export the routes an SLO
  watches at 0 from the start, or retire the SLO when the route leaves the request path
  ([runbook](runbook.md#slometricabsent)).
- **`latency`**: a Prometheus histogram (`<metric>_bucket`, `<metric>_count`) whose buckets include the threshold
  exactly: `threshold: "0.25"` needs a bucket `le="0.25"`. Count every request, also failed ones.
- **`age`**: a gauge holding the Unix time (seconds) of the last good run or the processing watermark, e.g.
  `last_success_timestamp_seconds`. A metric that never appeared (a job that never succeeded) is "SLI absent": a ticket.
  **A metric that disappears keeps growing old** (`absent: stale`, the default): the rule reads the last value seen
  within `max` + 1 day, so when the exporter — or the whole machine, and the job with it — is gone, the SLO burns and
  pages once that value is older than `max`, exactly as when the job fails and its exporter still answers. After
  `max` + 1 day without the metric the SLO has no data and "SLI absent" takes over (a ticket). Two consequences:
  retire the SLO together with the job (a metric removed on purpose burns too), and set `absent: unknown` for a gauge
  that is *unset on purpose* while its value cannot be known (then: no data, no burn, "SLI absent" after a few
  minutes — the behaviour before this option existed).
- **`ratio`**: both counters exist from the start (export them at 0): an absent error counter is "SLI absent", not
  zero errors — a ticket after about 10 minutes, whether the two are different counters or one counter told apart by
  `matchers`.
- **`probe`**: the URL answers 2xx within 5s (`http_2xx`). `service` / `port` / `path` resolve to
  `http://<service>.<namespace>.svc:<port><path>`; `url` probes anything else, and `prober: host:port` uses another
  blackbox exporter (probing from another machine, as users outside the cluster see it).

### Low traffic: minFailures

A burn-rate alert compares ratios. With a handful of requests one failure is a large ratio — 1 failed request of 4 in
an hour is 25 times the budget rate of a 99% objective — and a single failure paged. So for `availability`, `latency`
and `ratio` SLOs **a burn alert of severity `page` needs at least `minFailures` failed events within its long window**
(1h for fast burn, 6h for medium burn, of a 28d objective). Default **2**: a single failure never pages, however
little traffic there is; the second one within the window does.

```yaml
slos:
  - name: availability
    objective: 99
    minFailures: 5               # optional; default 2; 1 = no condition (Pyrra's alerts as they are)
    availability: { metric: http_requests_total, errors: 'code=~"5.."' }
```

- **Tickets are not held back.** One failure that really is a large share of a small budget still becomes a
  slow-burn ticket when the ratio says so: below the threshold a page degrades to a ticket, it does not vanish.
- With ordinary traffic nothing changes: a burn that pages has far more than two failures. Raise `minFailures` for a
  service where a few failures in an hour are noise (retried batch calls); keep it low where every failure is a user.
- Not for `probe`, `age` and `bool`: their events are evaluations (one every 15–30s), there is no low traffic.
- How it is made: Pyrra's alert of a page tier gets the severity `page-candidate-fast` / `-medium` (visible in
  Prometheus, notified to nobody), and a second rule fires `ErrorBudgetBurn` with `severity: page` and the same `slo`
  / `long` / `short` labels while the candidate fires and the failures are there — at most one evaluation later.
  Counted with `increase()`: an error series that first appears already above 0 does not count its first value
  (export the counters at 0, as the SLIs assume anyway).

## targets

Metrics endpoints **outside the cluster** — a machine, a VM, a device with an exporter — scraped into the application's
namespace of each environment, so that its SLOs, notifications and dashboards treat them like the application's own
pods. Rendered by the slo chart (`<name>-slo-<env>`; an application with targets and no SLOs gets it too).

```yaml
targets:
  - name: machine              # DNS label, unique in the application: the Service, job="machine", instance="machine"
    port: 9311
    path: /metrics             # default
    interval: 30s              # default
    scheme: http               # default; https
    address: 192.0.2.10        # optional, IPv4: rendered as the Service's EndpointSlice (see below to keep it out)
    environments: [prod]       # optional: only these
    down:                      # the alert ExternalTargetDown (not scraped: down, or no endpoint at all)
      severity: ticket         # default; page, info, or none (no alert)
      for: 5m                  # default
      activeWhen: 'max(last_over_time(machine_active{namespace="$namespace"}[1h])) == 1'   # optional (below)
```

Per target and environment the chart renders a **Service** `<name>` without a selector (headless, port `metrics`), a
**ServiceMonitor** `target-<name>` that discovers its endpoints through EndpointSlices, an **EndpointSlice** `<name>`
when `address` is given, and a **PrometheusRule** `target-<name>` with `ExternalTargetDown` unless
`down.severity: none`. The series carry `namespace="<app>-<env>"` (what SLO matchers and the notification routing
key on), `job` and `instance` = the target's name: the address never becomes a label.

- **Keeping the address out of the repository** (a public instance, a home network): leave `address` out and create
  the EndpointSlice yourself, from wherever your secrets live (a SOPS file applied by bootstrap, an operator):

  ```yaml
  apiVersion: discovery.k8s.io/v1
  kind: EndpointSlice
  metadata:
    name: machine                                   # any name
    namespace: shop-prod                            # <app>-<env>
    labels: { kubernetes.io/service-name: machine } # the target's name: this is what ties it to the Service
  addressType: IPv4
  ports: [{ name: metrics, port: 9311, protocol: TCP }]
  endpoints: [{ addresses: ["192.0.2.10"] }]
  ```

  Argo CD does not track it (no Application owns it), so prune never removes it. Until it exists, the target has no
  endpoint and `ExternalTargetDown` fires (a ticket by default).
- **The network path**: Prometheus scrapes from its pod; the machine must be reachable from the cluster's nodes (a VPN
  such as Tailscale on the nodes is enough: pod traffic leaves through the node). Allow the nodes' addresses on the
  exporter, nothing else.
- **`activeWhen`** limits `ExternalTargetDown` to the times a PromQL condition holds, e.g. while a switch metric of the
  target says it should be up; `$namespace` becomes the environment's namespace. The condition is joined with
  `and on()`, so it must return a sample (any labels) when active and nothing (or a false comparison) otherwise.
  The target's own metrics are absent while it is down: look back with `last_over_time(…[1h])`.
- Alerts on the target's metrics: [`alerts`](#alerts) below.
- Prometheus needs to list EndpointSlices (kube-prometheus-stack's ClusterRole grants it).

## alerts

Symptom alerts: **events an error budget does not express** — "a run paused", "no progress for 20 minutes", "the
machine is idle during an experiment" — one `PrometheusRule` `<name>-alerts` per environment, rendered by the slo
chart. They are notified on prod clusters like every alert with `severity` `page` / `ticket` (not from `-dev` /
`-staging` namespaces; [notify](configuration.md#notify), including its per-application `routes`).

```yaml
alerts:
  - name: RunPaused                    # the alert name: letters, digits, _
    expr: 'time() - max by (dir) (run_paused_timestamp_seconds{namespace="$namespace"}) < 1800'
    severity: page                     # page / ticket (default) / info (recorded, never notified)
    summary: "a run paused: {{ $labels.dir }}"   # Prometheus' template syntax works here
    runbook: https://runbooks.example/run-paused # a URL
  - name: MachineIdle
    expr: 'max_over_time(jobs_running{namespace="$namespace"}[15m]) == 0'
    for: 2m
    activeWhen: 'max(experiment_active{namespace="$namespace"}) == 1'   # only while an experiment period is on
    environments: [prod]               # optional: only these
```

- **`$namespace`** becomes the environment's namespace. Use it in every selector: `check` refuses an `expr` without
  it (one declaration serves every environment, and dev's alert must not read prod's series). Every alert carries
  `namespace=<app>-<env>` as a label, whatever `expr` aggregates away: the routing and the texts key on it.
- **`activeWhen`** (optional) is a PromQL condition that limits the alert to the times it holds: rendered as
  `(expr) and on() (activeWhen)`, so it must return a sample when active and nothing (or a false comparison)
  otherwise. Typical: a 0/1 switch metric exported next to the target's other metrics. With the switch's source down
  the condition is absent and the alert stays quiet: watch the source itself (e.g. the target's `ExternalTargetDown`
  with `down.activeWhen` looking back with `last_over_time`).
- `for` (default: fires at the first evaluation), `summary` (default `<app> <env>: <name>`).
- Error budgets stay with `slos`: use `alerts` for conditions that need someone now and have no budget to burn.

## traffic

Synthetic users, rendered per environment into a k6 Deployment `traffic` in the application's namespace: an open-loop
arrival rate (a slow service does not slow the users down), shaped like a day (quiet night, lunch and evening peaks,
bursts of 3× the peak at 12:00 and 20:00). They give the SLOs traffic in every environment and the fault experiments
something to break.

```yaml
traffic:
  peakRpm: 300                       # requests per minute at the day's peak, in an environment with scale 1
  requests:                          # weighted mix
    - { weight: 65, method: GET, service: web, port: 8080, path: "/" }
    - { weight: 7, method: POST, service: web, port: 8080, path: /orders, body: '{"amount": 100}',
        badBody: '{"amount": 0}', badRate: 0.05 }           # a share of users sends a request the API rejects (4xx)
    - { weight: 30, method: GET, service: hello, port: 8080, path: "/hello?name=user{rand}" }   # {rand} → 0..999
environments:
  - { name: dev, trafficScale: 0.3 }   # default 1; 0 = no synthetic traffic in that environment
```

- `service` / `port` / `path` resolve to `http://<service>.<app>-<env>.svc:<port><path>`: a Service of the same
  environment.
- `body` is sent as JSON (`Content-Type: application/json`); `badBody` replaces it for a share `badRate` of the
  requests (default 0.05). `{rand}` in `path` or a body becomes a random number 0..999 on every request.
- The day's shape comes from `platform.yaml`: a day of `traffic.dayMinutes` (default 1440, a real day aligned to the
  clock) in `timezone` (its standard offset: summer time is ignored here).

## Fault experiments and the fault switch

The experiment runner (ServiceAccount `experiment-runner` in `slo-experiments`) gets a Role in every namespace of an
application with SLOs (rendered by platform/slo): Chaos Mesh `PodChaos` / `NetworkChaos`, `Jobs` (an experiment's
load), and the ConfigMap **`<app>-faults`** — the convention for an application's own fault switch (an application
that reads e.g. `products-errors: "1"` from it can be made to fail on purpose). Experiments live next to the
application, in `examples/<app>/experiments/` (an instance: `apps/<app>/experiments/`, or the directories of
platform.yaml `regression.experiments`), and run on lab clusters only.
