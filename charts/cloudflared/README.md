# Cloudflared

A Helm chart for Cloudflare Tunnel (cloudflared) on Kubernetes. Securely
exposes services to the internet without opening ports or managing DNS.

## TL;DR

```bash
helm install cloudflared \
  oci://registry.example.com/example-org/helm-charts/cloudflared \
  --version <version>
```

## Introduction

Cloudflare Tunnel is a service that allows you to expose services running on
your network to the internet without opening inbound ports or managing firewall
rules.

<!-- markdownlint-disable-next-line MD013 -->
- **Home:** <https://developers.cloudflare.com/cloudflare-one/connections/connect-apps/>
- **Upstream:** <https://github.com/cloudflare/cloudflared>

## Prerequisites

- Kubernetes 1.21 or later
- A tunnel created in the Cloudflare dashboard, and its token in a Secret
- (Optional) Prometheus operator for metrics collection

## Parameters

### Image Configuration

<!-- markdownlint-disable MD013 MD060 -->
| Parameter | Default | Description |
| --- | --- | --- |
| `image.repository` | `cloudflare/cloudflared` | Container image repository |
| `image.tag` | see `values.yaml` | Image tag with digest pin |
| `image.pullPolicy` | `IfNotPresent` | Image pull policy |
<!-- markdownlint-enable MD013 MD060 -->

### Deployment Configuration

<!-- markdownlint-disable MD013 MD060 -->
| Parameter | Default | Description |
| --- | --- | --- |
| `nameOverride` | `""` | Partially overrides the chart name |
| `fullnameOverride` | `""` | Overrides the resource names |
| `replicaCount` | `1` | Number of tunnel replicas |
| `updateStrategy` | `{}` | Update strategy for rolling deployments |
| `logLevel` | `info` | Log level (debug, info, warn, error) |
<!-- markdownlint-enable MD013 MD060 -->

### Pod Resources and Scheduling

<!-- markdownlint-disable MD013 MD060 -->
| Parameter | Default | Description |
| --- | --- | --- |
| `resources.limits.cpu` | `100m` | CPU limit per pod |
| `resources.limits.memory` | `128Mi` | Memory limit per pod |
| `resources.requests.cpu` | `50m` | CPU request per pod |
| `resources.requests.memory` | `64Mi` | Memory request per pod |
| `nodeSelector` | `{}` | Node selector for pod placement |
| `affinity` | `{}` | Affinity rules for scheduling |
| `tolerations` | `[]` | Tolerations for node taints |
| `topologySpreadConstraints` | `[]` | Topology spread for pod distribution |
| `priorityClassName` | `""` | Priority class for pod scheduling |
| `podSecurityContext` | non-root 65532, seccomp `RuntimeDefault` | Pod security context |
| `securityContext` | read-only root, no privilege escalation, drop ALL | Container security context |
<!-- markdownlint-enable MD013 MD060 -->

### Tunnel Configuration

The tunnel and its routes are managed in the Cloudflare dashboard.

<!-- markdownlint-disable MD013 MD060 -->
| Parameter | Default | Description |
| --- | --- | --- |
| `managed.existingSecret` | `""` | Secret with the tunnel token (key: `cf-tunnel-token`) |
<!-- markdownlint-enable MD013 MD060 -->

### Monitoring

<!-- markdownlint-disable MD013 MD060 -->
| Parameter | Default | Description |
| --- | --- | --- |
| `metrics.enabled` | `false` | Add a ClusterIP Service for the metrics |
| `metrics.port` | `20241` | Port of cloudflared's local server (`/metrics`, `/ready`) |
| `probes.liveness.*` | enabled, `/ready`, every 10s, 3 failures | Restart when no connection to Cloudflare is up |
| `probes.readiness.*` | enabled, `/ready`, every 10s, 3 failures | Unready until a connection to Cloudflare is up |
<!-- markdownlint-enable MD013 MD060 -->

For the complete list of parameters, view `values.yaml`:

```bash
helm show values oci://registry.example.com/example-org/helm-charts/cloudflared
```

## Configuration Notes

### Tunnel Token

Create the Secret first and set `managed.existingSecret` to its name.
cloudflared reads the token from the `TUNNEL_TOKEN` environment variable, so
it does not show up in the process arguments. Without the Secret the chart
renders, but the pod cannot connect.

### Upgrading to 3.0.0

- `managed.token` is gone: put the token in a Secret.
- The `local.*` mode is gone: manage the tunnel in the Cloudflare dashboard.
- `managed.enabled` is ignored.

### Metrics Collection

cloudflared always runs its local server on `metrics.port`. It serves
Prometheus metrics on `/metrics` and `/ready`, which answers 200 while at
least one connection to Cloudflare is up; both probes use it. With
`metrics.enabled: true` the chart also adds a ClusterIP Service named
`<fullname>-metrics` for a scraper to target.

### Image Digest Pinning

The image tag includes a SHA256 digest (`@sha256:...`), ensuring immutable
image pulls and reproducible deployments.

### Pod Security and Tolerations

The pod runs as non-root user 65532 with the `RuntimeDefault` seccomp
profile (`podSecurityContext`). The container has a read-only root
filesystem, no privilege escalation and drops all capabilities
(`securityContext`).

Use `tolerations` and `nodeSelector` to schedule pods on specific nodes.
