# Without Kubernetes

The platform's alerting — SLOs with multi-window burn-rate alerts, targets, symptom alerts, notifications — for a
Prometheus that does not run in a cluster: a machine, a few containers under docker compose, one Prometheus next to
them. No cluster, no Argo CD, no instance repository.

```sh
slo-platform render --standalone website.yaml --notify notify.yaml --out generated
```

reads [app.yaml](app-yaml.md) declarations and writes plain files:

| File | What | Prometheus / Alertmanager setting |
|---|---|---|
| `generated/rules/<app>-<env>.yaml` | the SLOs' recording rules and `ErrorBudgetBurn` / `SLOMetricAbsent` alerts, `ExternalTargetDown` per target, the symptom alerts | `rule_files` |
| `generated/scrape/<app>-<env>.yaml` | `scrape_configs` of the targets and of the probe SLOs, with the labels the rules select on | `scrape_config_files` |
| `generated/alertmanager/alertmanager.yml`, `slo-platform.tmpl` | routing, receivers and texts of `notify` (only with `--notify`) | `--config.file` |
| `generated/rules/slo-platform.yaml` | the always-firing `Watchdog` (only with `notify.deadman`) | `rule_files` |

The rules are the ones a cluster gets, not a copy of them: the same chart ([platform/slo](../platform/slo)) renders
the declaration, Pyrra's own `generate` (the version the platform pins) turns the objectives into rule files, and
Alertmanager's configuration comes out of the same template a cluster uses. What is *not* there without a cluster:
the daily fault experiments, synthetic traffic, Pyrra's UI, Grafana.

## A minimal example

[examples/standalone](../examples/standalone): a website under docker compose.

**1. Declare** — `website.yaml`, the format of [app.yaml](app-yaml.md) without `components` (nothing is deployed):

```yaml
name: website
environments:
  - { name: prod }                   # the series' namespace label: website-prod
targets:                             # what Prometheus scrapes: compose service names, host names or IPv4 addresses
  - { name: web, address: web, port: 8080 }
  - { name: host, address: node-exporter, port: 9100 }
slos:
  - name: availability
    objective: 99.5
    availability: { metric: http_requests_total, matchers: 'job="web"', errors: 'code=~"5.."' }
  - name: reachable
    objective: 99.5
    probe: { url: "https://www.example.com/" }
  - name: backup-fresh
    objective: 99
    age: { metric: backup_last_success_timestamp_seconds, max: 26h }
alerts:
  - name: DiskAlmostFull
    expr: 'node_filesystem_avail_bytes{namespace="$namespace", mountpoint="/"} / node_filesystem_size_bytes{namespace="$namespace", mountpoint="/"} < 0.1'
    for: 15m
```

and who is told — `notify.yaml`, the [`notify`](configuration.md#notify) of a cluster's platform.yaml:

```yaml
language: en
notify:
  page:
    - { type: ntfy, topic: website-pages-change-me }
  ticket:
    - { type: slack, channel: "#website-tickets" }
```

**2. Render** — `slo-platform render --standalone website.yaml --notify notify.yaml --out generated`. It needs this
repository checked out (`bin/slo-platform`), Python 3 with PyYAML, [helm](https://helm.sh/docs/intro/install/), and
Pyrra: a `pyrra` binary on `PATH` (or `--pyrra <path>`, `$PYRRA`), else docker or podman runs Pyrra's image. The
output directory is safe to commit or to generate at deploy time; `rules/`, `scrape/` and `alertmanager/` in it are
replaced on every run.

**3. Point Prometheus and Alertmanager at the files** — `prometheus.yml`:

```yaml
rule_files: [generated/rules/*.yaml]
scrape_config_files: [generated/scrape/*.yaml]        # Prometheus 2.43 or later
alerting:
  alertmanagers: [{ static_configs: [{ targets: ["alertmanager:9093"] }] }]
```

and Alertmanager (0.34 or later, for the ntfy and Teams receivers) with
`--config.file=generated/alertmanager/alertmanager.yml`. [compose.yaml](../examples/standalone/compose.yaml) has the
whole set: Prometheus, Alertmanager, a blackbox exporter for the probe, node exporter for the machine. After a change:
render again, then reload both (`SIGHUP`).

## What differs from a cluster

- **`namespace` is a label, not a namespace.** Every rule selects `namespace="<app>-<env>"`, as in a cluster. The
  generated scrape configuration puts that label on everything it scrapes, with `job` and `instance` = the target's
  name. So **declare what the SLOs read as `targets`**; series scraped by a job of your own need
  `labels: { namespace: <app>-<env> }` in its `static_configs` to be seen. In `alerts`, `$namespace` becomes that
  value.
- **`targets[].address` is required** and may be a host name (a compose service): it is what Prometheus dials. (In a
  cluster it is optional and IPv4 only.)
- **Probe SLOs need `url`** (there is no Service to resolve) and a
  [blackbox exporter](https://github.com/prometheus/blackbox_exporter): `--prober host:port` (default
  `blackbox-exporter:9115`), or `prober:` per SLO. A prober on the same machine shares its fate: when the machine is
  gone nothing probes, so put one prober elsewhere for the SLO that pages.
- **Environments**: one file per `<app>-<env>`; `--env prod` renders only that one. As in a cluster, alerts of
  namespaces ending in `-dev` / `-staging` are not notified.
- **Secrets** stay out of every file: Alertmanager reads each from a file named after its key in `--secrets-dir`
  (default `/etc/alertmanager/secrets`), e.g. `/etc/alertmanager/secrets/slackWebhookUrl`. `render` prints the paths
  the receivers need; the keys are those of [notify](configuration.md#notify).
- **`notify.deadman`** pings an outside watcher while the whole path works; `render` adds the `Watchdog` rule it
  relies on (a cluster gets it from kube-prometheus-stack).
- `components`, `services` and `traffic` of a declaration are ignored: a cluster's app.yaml renders as it is, as long
  as its targets have addresses and its probes URLs.

## Recording the time of a backup

An `age` SLO reads a gauge holding the Unix time of the last good run. A job that is not a server writes it for node
exporter's textfile collector, at the end of a successful run:

```sh
echo "backup_last_success_timestamp_seconds $(date +%s)" > /var/lib/node_exporter/textfile/backup.prom.tmp \
  && mv /var/lib/node_exporter/textfile/backup.prom.tmp /var/lib/node_exporter/textfile/backup.prom
```

With node exporter declared as a target, `age: { metric: backup_last_success_timestamp_seconds, max: 26h }` does the
rest.
