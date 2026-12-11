# Application URL returns 503 / "Application is not available"

The OpenShift router returns 503 when it has no ready backend for the Route.

## Evidence (tool: check_route, then diagnose_workload)
`check_route` walks Route -> Service -> Endpoints -> Pods and names the broken link:

| Finding | Fix |
|---|---|
| Route not admitted | Host conflict with another Route, or invalid TLS cert/key; read the condition message |
| Service missing | Route `spec.to.name` typo, or the Service was deleted |
| targetPort matches no Service port | Route `spec.port.targetPort` must match a Service port **name** or number |
| Selector matches no pods | Label typo between Service selector and pod template, or workload scaled to 0 |
| Pods exist but none Ready | Readiness probe failing; run `diagnose_pod` on one pod |
| Chain looks fine | App returns errors itself (check logs), TLS re-encrypt CA mismatch, or a NetworkPolicy blocks the router namespace |

NetworkPolicy tip: if the namespace has a default-deny policy, it must allow ingress from the
`policy-group.network.openshift.io/ingress` namespace label (router traffic).