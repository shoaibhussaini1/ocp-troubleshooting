# OpenShift networking, DNS, Route, and TLS diagnostics

**Last reviewed:** 2026-12-13

For a timeout, DNS error, TLS failure, Route 503, or service connectivity alert, compare evidence at
each hop. Use existing read-only MCP tools (`check_route`, `get_events`, `query_metrics`) when
available and inspect sanitized Route, Service, EndpointSlice, NetworkPolicy and operator metadata.

## Trace the request path

1. Client hostname resolution and observed TLS/SNI/hostname error.
2. Route admission, host, target Service and target port.
3. Service selectors/ports and ready EndpointSlice addresses.
4. Pod readiness, listener port, and relevant application logs.
5. NetworkPolicy ingress/egress and namespace labels; CNI/OVN and DNS operator health.
6. For service mesh: Gateway/VirtualService/DestinationRule, subset labels, sidecar readiness,
   peer authentication and mTLS evidence, if those APIs are installed and authorized.

An empty endpoint set, `Route` not admitted, TLS hostname mismatch, and network timeout are distinct
findings. Do not infer a NetworkPolicy block without policy and flow evidence. Do not collect Secret
values or private keys. For certificate expiration, report metadata only.

**Current MCP coverage:** `check_route` walks Route -> Service -> Endpoints -> Pods, and
`diagnose_configuration` summarizes namespaced Istio VirtualServices, DestinationRules, Gateways,
PeerAuthentications, AuthorizationPolicies, ServiceEntries, and Sidecars when installed and
authorized. These are static configuration summaries; they do not trace traffic, prove Envoy
configuration sync, or test DNS/TLS/mTLS. NetworkPolicy flow analysis, DNS/TLS probes, and
EndpointSlice coverage are not implemented.