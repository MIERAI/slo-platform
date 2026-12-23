"""Tests of scripts/standalone.py and `slo-platform render --standalone` (docs/standalone.md): the scrape
configuration (pure), and — with helm and Pyrra (a binary or docker) — the example of examples/standalone rendered
end to end. scripts/validate.sh checks the same rendering with promtool and amtool."""
import importlib.machinery
import importlib.util
import os
import re
import shutil
import sys
import tempfile
import unittest

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import standalone  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_loader = importlib.machinery.SourceFileLoader("slo_platform", os.path.join(ROOT, "bin", "slo-platform"))
sp = importlib.util.module_from_spec(importlib.util.spec_from_loader("slo_platform", _loader))
_loader.exec_module(sp)
EXAMPLE = os.path.join(ROOT, "examples", "standalone")
TOOLS = shutil.which("helm") and (os.environ.get("PYRRA") or shutil.which("pyrra") or shutil.which("docker"))
quiet = lambda *a, **k: None   # noqa: E731


def load(path):
    with open(path) as f:
        return yaml.safe_load(f)


class Scrape(unittest.TestCase):
    APP = {"name": "shop", "environments": [{"name": "prod"}], "targets": [
        {"name": "web", "address": "web", "port": 8080},
        {"name": "db", "address": "192.0.2.10", "port": 9187, "path": "/m", "scheme": "https", "interval": "15s"},
        {"name": "lab", "address": "lab", "port": 1, "environments": ["dev"]}]}

    def test_targets_carry_the_labels_the_rules_select_on(self):
        web, db = standalone.target_scrapes(self.APP, "prod")
        self.assertEqual(web["job_name"], "shop-prod/web")
        self.assertEqual(web["static_configs"], [{"targets": ["web:8080"], "labels": {"namespace": "shop-prod"}}])
        self.assertEqual(web["relabel_configs"], [{"target_label": "job", "replacement": "web"},
                                                  {"target_label": "instance", "replacement": "web"}])
        self.assertEqual((web["metrics_path"], web["scheme"], web["scrape_interval"]), ("/metrics", "http", "30s"))
        self.assertEqual((db["metrics_path"], db["scheme"], db["scrape_interval"]), ("/m", "https", "15s"))
        self.assertEqual(db["static_configs"][0]["targets"], ["192.0.2.10:9187"])

    def test_probe(self):
        probe = {"kind": "Probe", "metadata": {"name": "shop-up", "namespace": "shop-prod"}, "spec": {
            "prober": {"url": "bb:9115"}, "module": "http_2xx", "interval": "15s",
            "targets": {"staticConfig": {"static": ["https://example.com/"], "labels": {"slo_probe": "shop-up"}}}}}
        (p,) = standalone.probe_scrapes([probe, {"kind": "Service"}])
        self.assertEqual(p["static_configs"], [{"targets": ["https://example.com/"],
                                                "labels": {"namespace": "shop-prod", "slo_probe": "shop-up"}}])
        self.assertEqual(p["params"], {"module": ["http_2xx"]})
        self.assertEqual(p["relabel_configs"][-1], {"target_label": "__address__", "replacement": "bb:9115"})

    def test_pyrra_is_the_version_the_platform_pins(self):
        self.assertRegex(standalone.pyrra_tag(), r"^v\d+\.\d+\.\d+$")


class Refusals(unittest.TestCase):
    def problems(self, **changes):
        d = load(os.path.join(EXAMPLE, "website.yaml"))
        d.update(changes)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        f = os.path.join(tmp, "any-name.yaml")
        with open(f, "w") as fh:
            yaml.safe_dump(d, fh)
        return sp.render_standalone([f], os.path.join(tmp, "out"), envs=changes.pop("_envs", None), say=quiet), tmp

    def assertProblem(self, needle, **changes):
        problems, tmp = self.problems(**changes)
        self.assertTrue(any(needle in p for p in problems), f"{needle!r} not in {problems}")
        self.assertFalse(os.path.exists(os.path.join(tmp, "out")), "nothing is written when a declaration is refused")

    def test_refusals(self):
        self.assertProblem("address: a host name or an IPv4 address is required", targets=[{"name": "web", "port": 1}])
        self.assertProblem("address: a host name", targets=[{"name": "web", "port": 1, "address": "http://web"}])
        self.assertProblem("probe: url", slos=[{"name": "up", "objective": 99, "probe": {"service": "a", "port": 1, "path": "/"}}])
        self.assertProblem("one of slos, targets, alerts is required", slos=[], targets=None, alerts=None)
        self.assertProblem("is not a DNS label", name="Web_Site")
        self.assertProblem("environments: a non-empty list is required", environments=[])


@unittest.skipUnless(TOOLS, "needs helm and Pyrra (a pyrra binary or docker)")
class Render(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.out = os.path.join(cls.tmp, "out")
        cls.lines = []
        cls.problems = sp.render_standalone([os.path.join(EXAMPLE, "website.yaml")], cls.out,
                                            os.path.join(EXAMPLE, "notify.yaml"), say=cls.lines.append)

    def test_files(self):
        self.assertEqual(self.problems, [])
        found = sorted(os.path.relpath(os.path.join(d, f), self.out) for d, _, fs in os.walk(self.out) for f in fs)
        self.assertEqual(found, ["alertmanager/alertmanager.yml", "alertmanager/slo-platform.tmpl",
                                 "rules/website-prod.yaml", "scrape/website-prod.yaml"])

    def test_rules_are_plain_rule_files_with_every_slo(self):
        doc = load(os.path.join(self.out, "rules", "website-prod.yaml"))
        self.assertEqual(list(doc), ["groups"])                      # no Kubernetes wrapping
        rules = [r for g in doc["groups"] for r in g["rules"]]
        burn = [r for r in rules if r.get("alert") == "ErrorBudgetBurn"]
        self.assertEqual({r["labels"]["slo"] for r in burn}, {"website-availability", "website-latency",
                                                               "website-reachable", "website-backup-fresh"})
        self.assertEqual({r["labels"]["namespace"] for r in burn}, {"website-prod"})
        self.assertEqual({r["labels"]["severity"] for r in burn},
                         {"page", "ticket", "page-candidate-fast", "page-candidate-medium"})
        alerts = {r["alert"] for r in rules if "alert" in r}
        self.assertEqual(alerts, {"ErrorBudgetBurn", "SLOMetricAbsent", "ExternalTargetDown", "DiskAlmostFull"})
        self.assertIn("slo:age_within_max:bool", {r.get("record") for r in rules})
        names = [g["name"] for g in doc["groups"]]
        self.assertEqual(len(names), len(set(names)), "group names are unique within a rule file")

    def test_page_condition_uses_pyrras_long_windows(self):
        """minFailures: the chart computes each page tier's long window itself (it cannot read Pyrra's). Held against
        the rules Pyrra generates, for several objective windows."""
        def seconds(d):   # Prometheus duration, e.g. 1h4m
            return sum(int(n) * {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[u]
                       for n, u in re.findall(r"(\d+)([smhdw])", d))
        for window in ("28d", "4w", "7d", "30d", "2w", "1d"):
            with self.subTest(window=window), tempfile.TemporaryDirectory() as tmp:
                app = {"name": "w", "environments": [{"name": "prod"}], "slos": [
                    {"name": "a", "objective": 99, "window": window, "severities": {"slowBurn": "page", "longTermBurn": "page"},
                     "availability": {"metric": "http_requests_total", "errors": 'code=~"5.."'}}]}
                objects = standalone.chart_objects(app, "prod", tmp)
                rules = [r for g in standalone.rule_groups(objects, tmp, standalone.pyrra_runner()) for r in g["rules"]]
                candidates = {r["labels"]["severity"]: r["labels"]["long"] for r in rules
                              if r.get("alert") == "ErrorBudgetBurn" and r["labels"]["severity"].startswith("page-candidate-")}
                pages = [r for r in rules if r.get("alert") == "ErrorBudgetBurn" and r["labels"]["severity"] == "page"]
                self.assertEqual(sorted(candidates), ["page-candidate-fast", "page-candidate-longterm",
                                                      "page-candidate-medium", "page-candidate-slow"])
                self.assertEqual(len(pages), 4)
                for r in pages:
                    tier = re.search(r'severity="(page-candidate-\w+)"', r["expr"]).group(1)
                    self.assertEqual(int(re.search(r"\[(\d+)s\]", r["expr"]).group(1)), seconds(candidates[tier]),
                                     f"{window} {tier}: Pyrra's long window is {candidates[tier]}")

    def test_scrape(self):
        jobs = {j["job_name"]: j for j in load(os.path.join(self.out, "scrape", "website-prod.yaml"))["scrape_configs"]}
        self.assertEqual(set(jobs), {"website-prod/web", "website-prod/host", "probe/website-prod/website-reachable"})
        probe = jobs["probe/website-prod/website-reachable"]
        self.assertEqual(probe["relabel_configs"][-1]["replacement"], standalone.PROBER)
        self.assertEqual(probe["static_configs"][0]["labels"], {"namespace": "website-prod", "slo_probe": "website-reachable"})

    def test_alertmanager(self):
        am = load(os.path.join(self.out, "alertmanager", "alertmanager.yml"))
        self.assertEqual(am["templates"], ["*.tmpl"])
        by = {r["name"]: r for r in am["receivers"]}
        self.assertEqual(by["ticket"]["slack_configs"][0]["api_url_file"], "/etc/alertmanager/secrets/slackWebhookUrl")
        self.assertEqual([r["receiver"] for r in am["route"]["routes"]][-2:], ["page", "ticket"])
        self.assertTrue(any("/etc/alertmanager/secrets/slackWebhookUrl" in line for line in self.lines), self.lines)
        self.assertNotIn("alertmanager-notify", yaml.safe_dump(am))

    def test_options(self):
        """--env, --prober, --secrets-dir; notify.deadman brings the Watchdog rule it waits for; an earlier run's
        files of a declaration since removed do not stay."""
        out = os.path.join(self.tmp, "out2")
        stale = os.path.join(out, "rules", "gone-prod.yaml")
        os.makedirs(os.path.dirname(stale))
        open(stale, "w").close()
        d = load(os.path.join(EXAMPLE, "website.yaml"))
        d["environments"] = [{"name": "dev"}, {"name": "prod"}]
        d["slos"] = [s for s in d["slos"] if "probe" in s]
        app, notify = os.path.join(self.tmp, "w.yaml"), os.path.join(self.tmp, "n.yaml")
        with open(app, "w") as f:
            yaml.safe_dump(d, f)
        with open(notify, "w") as f:
            yaml.safe_dump({"notify": {"ticket": [{"type": "discord"}], "deadman": {"url": "https://hc.example/ping"}}}, f)
        self.assertEqual(sp.render_standalone([app], out, notify, ["prod"], say=quiet, prober="probe.example:9115",
                                              secrets_dir="/run/secrets/"), [])
        self.assertEqual(sorted(os.listdir(os.path.join(out, "rules"))), ["slo-platform.yaml", "website-prod.yaml"])
        self.assertEqual(os.listdir(os.path.join(out, "scrape")), ["website-prod.yaml"])
        probe = load(os.path.join(out, "scrape", "website-prod.yaml"))["scrape_configs"][-1]
        self.assertEqual(probe["relabel_configs"][-1]["replacement"], "probe.example:9115")
        am = load(os.path.join(out, "alertmanager", "alertmanager.yml"))
        ticket = next(r for r in am["receivers"] if r["name"] == "ticket")
        self.assertEqual(ticket["discord_configs"][0]["webhook_url_file"], "/run/secrets/discordWebhookUrl")
        watchdog = load(os.path.join(out, "rules", "slo-platform.yaml"))["groups"][0]["rules"][0]
        self.assertEqual((watchdog["alert"], watchdog["expr"]), ("Watchdog", "vector(1)"))
        self.assertIn("--env qa: no declaration has this environment",
                      sp.render_standalone([app], out, envs=["qa"], say=quiet)[0])

    def test_notify_refusals(self):
        bad = os.path.join(self.tmp, "bad.yaml")
        app = os.path.join(EXAMPLE, "website.yaml")
        with open(bad, "w") as f:
            yaml.safe_dump({"page": [{"type": "ntfy", "topic": "t"}]}, f)
        self.assertIn("a mapping with notify", sp.render_standalone([app], os.path.join(self.tmp, "o3"), bad, say=quiet)[0])
        with open(bad, "w") as f:
            yaml.safe_dump({"notify": {"page": [{"type": "pager"}]}}, f)
        self.assertIn("notify", sp.render_standalone([app], os.path.join(self.tmp, "o3"), bad, say=quiet)[0])


if __name__ == "__main__":
    unittest.main()
