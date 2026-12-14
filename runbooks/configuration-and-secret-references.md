# Workload configuration and Secret-reference diagnostics

**Last reviewed:** 2026-12-13

Investigate `CreateContainerConfigError`, missing keys, failed mounts, invalid environment references,
service-account/RBAC/SCC denials, and external secret synchronization without retrieving Secret data.

## Evidence to collect

- Exact pod/container and owner-reference identity; event reason and full sanitized message.
- ConfigMap/Secret object existence and metadata only (name, namespace, UID, type, key names only
  when explicitly safe and authorized). Never request `.data`, `.stringData`, tokens, or decoded values.
- Referenced key names, `optional` flags, projected-volume sources, service account, SCC admission
  message, and external-secrets operator status when installed.
- Whether only the affected workload or multiple consumers are failing, plus change/reconciliation
  timestamps.

`Forbidden` means permission denied, not missing. Redaction is best effort; do not return raw object
payloads to a model. An absent reference may explain startup failure, but external secret controller
health and intended source configuration may still be unknown.

## Read-only MCP coverage

Use `diagnose_configuration(cluster_name, namespace, workload_name, resource_kind)` for a
Deployment, StatefulSet, DaemonSet, DeploymentConfig, Job, or CronJob. The tool:

- extracts ConfigMap and Secret references from init, application, and ephemeral container env,
  `envFrom`, direct/projected volumes, and image-pull Secret references;
- reads referenced ConfigMaps by exact name and reports metadata plus key names only, comparing
  explicitly referenced required and optional keys without returning any ConfigMap values; optional
  missing keys/objects are identified separately from required references;
- reports recent events for selected pods, where missing object/key and mount errors may appear;
- reports the SCC annotation assigned to selected pods and a bounded summary of that SCC's policy;
- finds direct RoleBinding and ClusterRoleBinding subjects matching the workload service account,
  then summarizes the referenced Role/ClusterRole rules;
- summarizes namespaced Istio VirtualServices, DestinationRules, Gateways, PeerAuthentications,
  AuthorizationPolicies, ServiceEntries, and Sidecars when their APIs and permissions are available.

Secret and token object reads remain blocked. Secret references are names only; event evidence may
indicate a missing object or key, but the tool cannot validate Secret existence, keys, contents, or
external-secret synchronization. RBAC results cover direct service-account subjects in the retrieved
binding pages, not group membership or a complete effective-authorization calculation. Istio output
is static configuration evidence; it does not establish proxy sync, traffic behavior, or successful
mTLS. Unsupported CRDs and denied reads remain unavailable rather than being reported healthy.

For a single resource not covered by the scoped diagnostic, use `describe_resource` with its kind,
name, and namespace. Secret/token kinds remain denied.
