# Documentation

| Document | For |
|---|---|
| [concepts.md](concepts.md) | What an SLO is here, alert layers, why alerts are tested, error budget policy |
| [roadmap.md](roadmap.md) | Where the project is going, phase by phase |
| [quickstart.md](quickstart.md) | From nothing to the first passing experiment on kind; the end-to-end test (`scripts/e2e.sh`) |
| [app-yaml.md](app-yaml.md) | `app.yaml`: environments, components, SLOs, targets outside the cluster, symptom alerts, synthetic traffic, the metric conventions |
| [standalone.md](standalone.md) | Without Kubernetes: `slo-platform render --standalone` for a Prometheus outside a cluster (a machine, docker compose) |
| [experiments.md](experiments.md) | Fault experiments: the file format, predictions, running one, the daily regression, safety |
| [configuration.md](configuration.md) | The instance repository, `platform.yaml`, secrets; `slo-platform init` / `check` / `upgrade` |
| [runbook.md](runbook.md) | What to do when each alert fires (burn per SLI type, SLI absent, the regression's tickets) |
