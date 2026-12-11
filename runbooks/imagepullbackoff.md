# ImagePullBackOff / ErrImagePull

The kubelet cannot pull the container image.

## Evidence (tools: diagnose_pod, get_events)
Read the `Failed` event message. It tells you which case you have:
| Message contains | Cause | Fix |
|---|---|---|
| `manifest unknown` / `not found` | Tag doesn't exist (typo, pipeline didn't push, tag deleted by cleanup) | Check the registry for the tag; fix the image reference |
| `unauthorized` / `authentication required` | Pull secret missing, expired, or not linked to the pod's service account | Check `describe_resource kind=serviceaccount name=<sa>` for imagePullSecrets |
| `x509` / `certificate signed by unknown authority` | Registry CA not trusted by the cluster | Platform team: add the CA to `image.config.openshift.io/cluster` |
| `i/o timeout` / `no such host` | Registry unreachable from nodes (proxy, firewall, DNS) | Check cluster-wide proxy and egress rules |
| `toomanyrequests` | Docker Hub rate limit | Mirror the image into our internal registry |

Note: this tool can never read Secret contents; that is by design. Check the pull secret by name and age only.