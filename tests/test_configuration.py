"""Configuration diagnostics: bounded metadata-only checks with a fake oc client."""

import json

from ocp_troubleshooter import configuration as conf


def workload():
    return {
        "kind": "Deployment",
        "metadata": {"name": "api", "namespace": "shop"},
        "spec": {
            "selector": {"matchLabels": {"app": "api"}},
            "template": {"spec": {
                "serviceAccountName": "api-sa",
                "imagePullSecrets": [{"name": "registry-auth"}],
                "initContainers": [{"name": "init", "env": [
                    {"name": "MODE", "valueFrom": {"configMapKeyRef": {
                        "name": "api-config", "key": "mode", "optional": True}}},
                    {"name": "FEATURE", "valueFrom": {"configMapKeyRef": {
                        "name": "api-config", "key": "feature-flag", "optional": True}}},
                    {"name": "PASS", "valueFrom": {"secretKeyRef": {
                        "name": "db-auth", "key": "password"}}}],
                    "envFrom": [{"secretRef": {"name": "init-auth"}}]}],
                "containers": [{"name": "api", "envFrom": [{"configMapRef": {"name": "api-env"}},
                                                                  {"configMapRef": {"name": "optional-env", "optional": True}}],
                                "env": [{"name": "URL", "valueFrom": {"configMapKeyRef": {
                                    "name": "api-config", "key": "url"}}}]}],
                "volumes": [{"name": "config", "configMap": {"name": "mounted-config"}},
                            {"name": "tls", "secret": {"secretName": "tls-auth"}},
                            {"name": "projected", "projected": {"sources": [
                                {"configMap": {"name": "projected-config"}},
                                {"secret": {"name": "projected-auth"}}]}}],
            }},
        },
    }


def append_rules(fake_env, extra):
    path = fake_env["tmp"] / "rules.json"
    rules = json.loads(path.read_text())
    path.write_text(json.dumps(extra + rules))


def base_rules():
    j = json.dumps
    wk = workload()
    pod = {"kind": "Pod", "metadata": {"name": "api-abc", "namespace": "shop",
           "annotations": {"openshift.io/scc": "restricted-v2"}, "labels": {"app": "api"}}}
    return [
        {"match": ["get deployment api -n shop"], "stdout": j(wk)},
        {"match": ["get pods -n shop -l app=api --limit=100"], "stdout": j({"items": [pod]})},
        {"match": ["get events -n shop", "involvedObject.name=api-abc"], "stdout": j({"items": [
            {"type": "Warning", "reason": "FailedMount", "message": "MountVolume.SetUp failed for volume tls: secret tls-auth not found",
             "involvedObject": {"kind": "Pod", "name": "api-abc"}}]})},
        {"match": ["get rolebindings -n shop --limit=200"], "stdout": j({"items": [
            {"metadata": {"name": "api-read", "namespace": "shop"},
             "roleRef": {"kind": "Role", "name": "api-role"},
             "subjects": [{"kind": "ServiceAccount", "name": "api-sa", "namespace": "shop"}]}]})},
        {"match": ["get clusterrolebindings --limit=200"], "stdout": j({"items": [
            {"metadata": {"name": "api-view"}, "roleRef": {"kind": "ClusterRole", "name": "api-view"},
             "subjects": [{"kind": "ServiceAccount", "name": "api-sa", "namespace": "shop"}]}]})},
        {"match": ["get role api-role -n shop"], "stdout": j({"rules": [
            {"apiGroups": [""], "resources": ["configmaps"], "verbs": ["get", "list"]}]})},
        {"match": ["get clusterrole api-view"], "stdout": j({"rules": [
            {"apiGroups": [""], "resources": ["pods"], "verbs": ["get"]}]})},
        {"match": ["get securitycontextconstraints restricted-v2"], "stdout": j({
            "allowPrivilegedContainer": False, "allowPrivilegeEscalation": False,
            "runAsUser": {"type": "MustRunAsRange"}, "seLinuxContext": {"type": "MustRunAs"},
            "volumes": ["configMap", "secret", "projected"], "allowedCapabilities": [],
            "requiredDropCapabilities": ["ALL"]})},
    ]


def test_reference_extraction_covers_env_volumes_service_account_and_pull_secrets():
    refs = conf.references(workload())
    assert refs == {
        "configmaps": {"api-config": ["url"], "api-env": [], "mounted-config": [],
                       "optional-env": [], "projected-config": []},
        "optional_configmap_keys": {"api-config": ["feature-flag", "mode"]},
        "optional_configmaps": ["optional-env"],
        "secrets": ["db-auth", "init-auth", "projected-auth", "tls-auth"],
        "image_pull_secrets": ["registry-auth"], "service_account": "api-sa",
    }


def test_configmap_summary_reports_key_presence_without_values():
    summary = conf.configmap_summary({"metadata": {"namespace": "shop", "name": "api-config"},
                                      "data": {"mode": "production-secret-like-value"},
                                      "binaryData": {"cert": "base64-secret-like-value"}}, ["mode", "missing"])
    assert "referenced keys present=['mode']" in summary
    assert "referenced keys missing=['missing']" in summary
    assert "production-secret-like-value" not in summary
    assert "base64-secret-like-value" not in summary


def test_pod_template_supports_cronjob_shape():
    cronjob = {"kind": "CronJob", "spec": {"jobTemplate": {"spec": {"template": {
        "spec": {"containers": [{"name": "job", "envFrom": [{"configMapRef": {"name": "job-config"}}]}]}}}}}}
    assert conf.references(cronjob)["configmaps"] == {"job-config": []}


def test_diagnose_configuration_checks_configmaps_scc_rbac_istio_and_never_reads_secrets(fake_env):
    j = json.dumps
    extra = base_rules()
    extra += [
        {"match": ["get configmap api-config -n shop"], "stdout": j({"metadata": {
            "name": "api-config", "namespace": "shop", "uid": "cm-1"},
            "data": {"mode": "DO_NOT_RETURN_CONFIGMAP_VALUE"}})},
        {"match": ["get configmap api-env -n shop"], "stderr": "Error from server (Forbidden): configmaps is forbidden", "rc": 1},
        {"match": ["get configmap mounted-config -n shop"], "stdout": j({"metadata": {
            "name": "mounted-config", "namespace": "shop"}, "data": {"settings": "safe"}})},
        {"match": ["get configmap projected-config -n shop"], "stdout": j({"metadata": {
            "name": "projected-config", "namespace": "shop"}, "data": {}})},
        {"match": ["get configmap optional-env -n shop"],
         "stderr": "Error from server (NotFound): configmaps 'optional-env' not found", "rc": 1},
        {"match": ["get virtualservices.networking.istio.io -n shop --limit=100"], "stdout": j({"items": [{
            "metadata": {"name": "api", "namespace": "shop"},
            "spec": {"hosts": ["api.example.test"], "http": [{"route": [{"destination": {
                "host": "api", "subset": "stable", "port": {"number": 8080}}}]}]}}]})},
        {"match": ["get destinationrules.networking.istio.io -n shop --limit=100"], "stdout": j({"items": [{
            "metadata": {"name": "api", "namespace": "shop"}, "spec": {"host": "api",
                "subsets": [{"name": "stable"}], "trafficPolicy": {"tls": {"mode": "ISTIO_MUTUAL"}}}}]})},
        {"match": ["get gateways.networking.istio.io -n shop --limit=100"], "stdout": j({"items": [{
            "metadata": {"name": "edge", "namespace": "shop"}, "spec": {"servers": [{"hosts": ["api.example.test"],
                "port": {"number": 443, "protocol": "HTTPS"}, "tls": {"mode": "SIMPLE"}}]}}]})},
        {"match": ["get peerauthentications.security.istio.io -n shop --limit=100"], "stdout": j({"items": [{
            "metadata": {"name": "default", "namespace": "shop"}, "spec": {"mtls": {"mode": "STRICT"}}}]})},
        {"match": ["get authorizationpolicies.security.istio.io -n shop --limit=100"], "stdout": j({"items": [{
            "metadata": {"name": "api-access", "namespace": "shop"}, "spec": {"action": "ALLOW",
                "selector": {"matchLabels": {"app": "api"}}, "rules": [{"from": [{"source": {
                    "namespaces": ["frontend"]}}], "to": [{"operation": {"methods": ["GET"], "paths": ["/health"]}}]}]}}]})},
        {"match": ["get serviceentries.networking.istio.io -n shop --limit=100"], "stdout": j({"items": [{
            "metadata": {"name": "partner", "namespace": "shop"}, "spec": {"hosts": ["partner.example.test"],
                "resolution": "DNS", "ports": [{"number": 443}]}}]})},
        {"match": ["get sidecars.networking.istio.io -n shop --limit=100"], "stdout": j({"items": [{
            "metadata": {"name": "api", "namespace": "shop"}, "spec": {"workloadSelector": {
                "labels": {"app": "api"}}, "egress": [{"hosts": ["./*"]}]}}]})},
    ]
    append_rules(fake_env, extra)

    out = fake_env["server"].diagnose_configuration("dev-qa", "shop", "api")

    for expected in ("ConfigMap shop/api-config: exists", "referenced keys present=['mode']",
                     "referenced keys missing=['url']", "ConfigMap shop/api-env: evidence unavailable",
                     "optional referenced keys missing=['feature-flag']",
                     "Optional ConfigMap reference shop/optional-env",
                     "an optional reference does not imply a workload failure",
                     "not treated as absent", "Secret references (metadata only)", "db-auth", "tls-auth",
                     "FailedMount", "restricted-v2", "MustRunAsRange", "Binding shop/api-read -> Role api-role",
                     "resources=configmaps; verbs=get,list", "Binding cluster/api-view -> ClusterRole api-view",
                     "VirtualService shop/api", "DestinationRule shop/api", "ISTIO_MUTUAL",
                     "Gateway shop/edge", "PeerAuthentication shop/default", "mTLS mode=STRICT",
                     "AuthorizationPolicy shop/api-access", "namespaces", "methods", "ServiceEntry shop/partner",
                     "Sidecar shop/api", "group membership", "proxy sync"):
        assert expected in out
    assert "DO_NOT_RETURN_CONFIGMAP_VALUE" not in out
    assert "api.example.test" in out
    calls = fake_env["calls"]()
    assert not any("get secret" in " ".join(call).lower() for call in calls)
    assert not any("get secrets" in " ".join(call).lower() for call in calls)


def test_diagnose_configuration_marks_absent_istio_apis_and_no_pods(fake_env):
    j = json.dumps
    extra = [
        {"match": ["get deployment api -n shop"], "stdout": j(workload())},
        {"match": ["get pods -n shop -l app=api --limit=100"], "stdout": j({"items": []})},
        {"match": ["get rolebindings -n shop --limit=200"], "stdout": j({"items": []})},
        {"match": ["get clusterrolebindings --limit=200"], "stdout": j({"items": []})},
    ]
    for kind in ("virtualservices.networking.istio.io", "destinationrules.networking.istio.io",
                 "gateways.networking.istio.io", "peerauthentications.security.istio.io",
                 "authorizationpolicies.security.istio.io", "serviceentries.networking.istio.io",
                 "sidecars.networking.istio.io"):
        extra.append({"match": [f"get {kind} -n shop --limit=100"],
                      "stderr": f'error: the server doesn\'t have a resource type "{kind}"', "rc": 1})
    append_rules(fake_env, extra)

    out = fake_env["server"].diagnose_configuration("dev-qa", "shop", "api")

    assert "No selected pods are available" in out
    assert "SCC assignment" in out
    assert "APIs absent/unavailable:" in out
    assert "virtualservices.networking.istio.io" in out
    assert "no readable Istio resources found" in out


def test_diagnose_configuration_reports_forbidden_reads_as_unavailable(fake_env):
    j = json.dumps
    extra = [
        {"match": ["get deployment api -n shop"], "stdout": j(workload())},
        {"match": ["get pods -n shop -l app=api --limit=100"],
         "stderr": "Error from server (Forbidden): pods is forbidden", "rc": 1},
        {"match": ["get configmap api-config -n shop"],
         "stderr": "Error from server (Forbidden): configmaps is forbidden", "rc": 1},
        {"match": ["get configmap api-env -n shop"],
         "stderr": "Error from server (Forbidden): configmaps is forbidden", "rc": 1},
        {"match": ["get configmap mounted-config -n shop"],
         "stderr": "Error from server (Forbidden): configmaps is forbidden", "rc": 1},
        {"match": ["get configmap projected-config -n shop"],
         "stderr": "Error from server (Forbidden): configmaps is forbidden", "rc": 1},
        {"match": ["get rolebindings -n shop --limit=200"],
         "stderr": "Error from server (Forbidden): rolebindings is forbidden", "rc": 1},
        {"match": ["get clusterrolebindings --limit=200"],
         "stderr": "Error from server (Forbidden): clusterrolebindings is forbidden", "rc": 1},
        {"match": ["get virtualservices.networking.istio.io -n shop --limit=100"],
         "stderr": "Error from server (Forbidden): virtualservices is forbidden", "rc": 1},
    ]
    append_rules(fake_env, extra)

    out = fake_env["server"].diagnose_configuration("dev-qa", "shop", "api")

    assert "Pods/SCC assignment: unavailable" in out
    assert "Namespaced RoleBindings: unavailable" in out
    assert "ClusterRoleBindings: unavailable" in out
    assert "Istio resources in namespace" in out
    assert "virtualservices.networking.istio.io: unavailable" in out
    assert "ConfigMap shop/api-config: evidence unavailable" in out
    assert "not treated as absent" in out


def test_diagnose_configuration_rejects_unsupported_kind_and_invalid_name(fake_env):
    server = fake_env["server"]
    assert "ERROR:" in server.diagnose_configuration("dev-qa", "shop", "api", "pod")
    assert "ERROR:" in server.diagnose_configuration("dev-qa", "shop", "../api")
    assert fake_env["calls"]() == []


def test_diagnose_configuration_reports_binding_page_truncation(fake_env):
    j = json.dumps
    append_rules(fake_env, [
        {"match": ["get deployment api -n shop"], "stdout": j(workload())},
        {"match": ["get pods -n shop -l app=api --limit=100"], "stdout": j({"items": []})},
        {"match": ["get rolebindings -n shop --limit=200"], "stdout": j({"items": [],
            "metadata": {"continue": "opaque-page-token"}})},
        {"match": ["get clusterrolebindings --limit=200"], "stdout": j({"items": []})},
    ] + [{"match": [f"get {kind} -n shop --limit=100"], "stdout": j({"items": []})}
         for kind in ("virtualservices.networking.istio.io", "destinationrules.networking.istio.io",
                      "gateways.networking.istio.io", "peerauthentications.security.istio.io",
                      "authorizationpolicies.security.istio.io", "serviceentries.networking.istio.io",
                      "sidecars.networking.istio.io")])

    out = fake_env["server"].diagnose_configuration("dev-qa", "shop", "api")

    assert "reached its 200-item page limit" in out


def test_diagnose_configuration_accepts_cronjob_without_any_configuration_refs(fake_env):
    j = json.dumps
    cronjob = {"kind": "CronJob", "metadata": {"name": "batch", "namespace": "shop"},
               "spec": {"jobTemplate": {"spec": {"template": {"spec": {
                   "containers": [{"name": "job", "image": "example.test/batch:1"}]}}}}}}
    extra = [
        {"match": ["get cronjob batch -n shop"], "stdout": j(cronjob)},
        {"match": ["get rolebindings -n shop --limit=200"], "stdout": j({"items": []})},
        {"match": ["get clusterrolebindings --limit=200"], "stdout": j({"items": []})},
    ] + [{"match": [f"get {kind} -n shop --limit=100"], "stdout": j({"items": []})}
         for kind in ("virtualservices.networking.istio.io", "destinationrules.networking.istio.io",
                      "gateways.networking.istio.io", "peerauthentications.security.istio.io",
                      "authorizationpolicies.security.istio.io", "serviceentries.networking.istio.io",
                      "sidecars.networking.istio.io")]
    append_rules(fake_env, extra)

    out = fake_env["server"].diagnose_configuration("dev-qa", "shop", "batch", "cronjob")

    assert "cronjob batch configuration" in out.lower()
    assert "ServiceAccount: shop/default" in out
    assert "no direct references found" in out
    assert "none found in the pod template" in out
    assert "no matching" not in out.lower()
    assert not any("get configmap" in " ".join(call).lower() for call in fake_env["calls"]())


def test_describe_resource_covers_istio_and_scc_but_never_secrets(fake_env):
    append_rules(fake_env, [
        {"match": ["describe authorizationpolicies.security.istio.io api-access -n shop"],
         "stdout": "Name: api-access\nAction: ALLOW\n"},
        {"match": ["describe securitycontextconstraints restricted-v2"],
         "stdout": "Name: restricted-v2\n"},
    ])
    server = fake_env["server"]

    assert "Action: ALLOW" in server.describe_resource(
        "dev-qa", "authorizationpolicies.security.istio.io", "api-access", "shop")
    assert "Name: restricted-v2" in server.describe_resource(
        "dev-qa", "securitycontextconstraints", "restricted-v2")
    assert server.describe_resource("dev-qa", "secret", "db-auth", "shop").startswith("ERROR:")
    assert not any("describe secret" in " ".join(call).lower() for call in fake_env["calls"]())
