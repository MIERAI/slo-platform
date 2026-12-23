"""scripts/appdesc.py: where an instance keeps its applications and experiments (platform.yaml instance.apps,
regression.experiments) and the metadata of an application's namespaces (as the ApplicationSet sets it)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import appdesc  # noqa: E402


class Layout(unittest.TestCase):
    def test_apps_dir(self):
        self.assertEqual(appdesc.apps_dir({}), "apps")
        self.assertEqual(appdesc.apps_dir(None), "apps")
        self.assertEqual(appdesc.apps_dir({"instance": {"apps": "."}}), ".")
        self.assertEqual(appdesc.apps_dir({"instance": {"apps": "deploy/apps"}}), "deploy/apps")

    def test_experiment_dirs(self):
        self.assertEqual(appdesc.experiment_dirs({}), ["apps/*/experiments"])
        self.assertEqual(appdesc.experiment_dirs({"instance": {"apps": "."}}), ["*/experiments"])
        self.assertEqual(appdesc.experiment_dirs({"regression": {"experiments": "experiments"}}), ["experiments"])
        self.assertEqual(appdesc.experiment_dirs({"regression": {"experiments": ["a", "b/*"]}}), ["a", "b/*"])


class NamespaceMetadata(unittest.TestCase):
    def test_default(self):
        self.assertEqual(appdesc.namespace_metadata({"name": "shop"}, "dev"), {
            "labels": {"slo-platform/app": "shop", "slo-platform/env": "dev"},
            "annotations": {"chaos-mesh.org/inject": "enabled"}})
        self.assertEqual(appdesc.namespace_metadata({"name": "shop", "signedImages": True}, "dev")["labels"],
                         {"slo-platform/app": "shop", "slo-platform/env": "dev", "slo-platform/image-signatures": "required"})

    def test_without_chaos_mesh(self):
        self.assertEqual(appdesc.namespace_metadata({"name": "shop"}, "dev", chaos=False)["annotations"], {})

    def test_precedence(self):
        """platform-wide, app.yaml over it, the platform's own over both"""
        platform = {"applications": {"namespaceLabels": {"a": "platform", "b": "platform", "slo-platform/app": "x"},
                                     "namespaceAnnotations": {"n": "platform", "chaos-mesh.org/inject": "no"}}}
        d = {"name": "shop", "namespace": {"labels": {"b": "app", "slo-platform/env": "y"}, "annotations": {"n": "app"}}}
        self.assertEqual(appdesc.namespace_metadata(d, "prod", platform), {
            "labels": {"a": "platform", "b": "app", "slo-platform/app": "shop", "slo-platform/env": "prod"},
            "annotations": {"n": "app", "chaos-mesh.org/inject": "enabled"}})



class Applications(unittest.TestCase):
    """applications(): the platform's slo chart per environment for slos, targets and / or alerts (as the ApplicationSet)."""
    D = {"name": "shop", "dir": "shop", "environments": [{"name": "dev"}, {"name": "prod"}],
         "components": [{"name": "shop", "kustomize": "deploy"}]}

    def slo_apps(self, **extra):
        return [a for a in appdesc.applications({**self.D, **extra}) if a["path"] == "platform/slo"]

    def test_none_without_slos_or_targets(self):
        self.assertEqual(self.slo_apps(), [])

    def test_slos_only_unchanged(self):
        a = self.slo_apps(slos=[{"name": "x"}])
        self.assertEqual([x["values_object"] for x in a],
                         [{"app": "shop", "env": "dev", "slos": [{"name": "x"}]},
                          {"app": "shop", "env": "prod", "slos": [{"name": "x"}]}])

    def test_targets_only(self):
        t = [{"name": "machine", "port": 9311}]
        a = self.slo_apps(targets=t)
        self.assertEqual([x["name"] for x in a], ["shop-slo-dev", "shop-slo-prod"])
        self.assertEqual(a[1]["values_object"], {"app": "shop", "env": "prod", "slos": [], "targets": t})
        self.assertEqual(a[1]["namespace"], "shop-prod")

    def test_alerts_only(self):
        al = [{"name": "Stuck", "expr": "vector(1)"}]
        a = self.slo_apps(alerts=al)
        self.assertEqual(a[0]["values_object"], {"app": "shop", "env": "dev", "slos": [], "alerts": al})

    def test_no_components(self):
        """An application that only observes: nothing but the slo chart's Applications."""
        d = {k: v for k, v in self.D.items() if k != "components"}
        a = appdesc.applications({**d, "targets": [{"name": "machine", "port": 9311}]})
        self.assertEqual([x["name"] for x in a], ["shop-slo-dev", "shop-slo-prod"])
        self.assertEqual(appdesc.applications({**d, "components": [], "alerts": [{"name": "A", "expr": "up"}]})[0]["path"],
                         "platform/slo")


if __name__ == "__main__":
    unittest.main()
