# PrivateBin

A Helm chart for deploying PrivateBin, a minimal and encrypted online
pastebin service, on Kubernetes.

## TL;DR

```bash
helm install privatebin oci://registry.example.com/example-org/helm-charts/privatebin --version <version>
```

## Introduction

PrivateBin is a minimalist, open-source online pastebin where the server has
zero knowledge of pasted data. All text is encrypted in the browser using
AES-256 before transmission, and the server cannot decrypt it. For more
information, see the [PrivateBin website](https://privatebin.info/) and
[GitHub repository](https://github.com/PrivateBin/PrivateBin).

## Prerequisites

- Kubernetes 1.21.0 or later
- Helm 3.8 or later
- PersistentVolume provisioner (if persistence is enabled)

## Parameters

### Image

<!-- markdownlint-disable MD013 MD060 -->
| Parameter               | Description                            | Default                                                                                              |
|------------------------|----------------------------------------|------------------------------------------------------------------------------------------------------|
| `image.repository`     | Docker repository                      | `privatebin/nginx-fpm-alpine`                                                                      |
| `image.tag`            | Image tag with digest                  | see `values.yaml`                                                                                |
| `image.pullPolicy`     | Image pull policy                      | `IfNotPresent`                                                                                     |
<!-- markdownlint-enable MD013 MD060 -->

### Deployment

<!-- markdownlint-disable MD013 MD060 -->
| Parameter               | Description                            | Default    |
|------------------------|----------------------------------------|------------|
| `nameOverride` | Partially overrides the chart name | `""` |
| `fullnameOverride` | Overrides the resource names | `""` |
| `replicaCount`         | Number of replicas                     | `1`        |
| `updateStrategy`       | Deployment update strategy             | `{type: Recreate}` |
| `priorityClassName`    | Priority class for the pod             | `""`       |
<!-- markdownlint-enable MD013 MD060 -->

### Pod Spec

<!-- markdownlint-disable MD013 MD060 -->
| Parameter               | Description                            | Default                                   |
|------------------------|----------------------------------------|-------------------------------------------|
| `resources.requests.memory` | Memory request per pod             | `128Mi`                                   |
| `resources.requests.cpu`    | CPU request per pod                | `100m`                                    |
| `resources.limits.memory`   | Memory limit per pod               | `256Mi`                                   |
| `resources.limits.cpu`      | CPU limit per pod                  | `200m`                                    |
| `nodeSelector`         | Node selector for pod placement        | `{}`                                      |
| `affinity`             | Pod affinity configuration             | `{}`                                      |
| `tolerations`          | Pod tolerations                        | `[]`                                      |
<!-- markdownlint-enable MD013 MD060 -->

### Security

<!-- markdownlint-disable MD013 MD060 -->
| Parameter                           | Description                     | Default                        |
|-------------------------------------|---------------------------------|--------------------------------|
| `podSecurityContext.runAsNonRoot`   | Refuse to start as root         | `true`                         |
| `podSecurityContext.runAsUser`      | Pod UID                         | `65534`                        |
| `podSecurityContext.runAsGroup`     | Pod GID                         | `82`                           |
| `podSecurityContext.fsGroup`        | Filesystem group                | `82`                           |
| `podSecurityContext.fsGroupChangePolicy` | When to chown the volume   | `OnRootMismatch`               |
| `podSecurityContext.seccompProfile.type` | Seccomp profile            | `RuntimeDefault`               |
| `securityContext.readOnlyRootFilesystem` | Read-only root | `true`          |
| `securityContext.privileged` | Privileged mode               | `false`                        |
| `securityContext.allowPrivilegeEscalation` | Allow privilege escalation | `false` |
| `securityContext.capabilities.drop` | Dropped capabilities | `[ALL]` |
<!-- markdownlint-enable MD013 MD060 -->

### Service

<!-- markdownlint-disable MD013 MD060 -->
| Parameter               | Description                            | Default    |
|------------------------|----------------------------------------|------------|
| `service.type`         | Kubernetes service type                | `ClusterIP` |
| `service.port`         | Service port                           | `80`       |
| `service.targetPort`   | Container target port                  | `8080`     |
<!-- markdownlint-enable MD013 MD060 -->

### Storage

<!-- markdownlint-disable MD013 MD060 -->
| Parameter                   | Description                | Default    |
|-----------------------------|-----------------------------|-----------|
| `persistence.enabled`       | Enable PersistentVolumeClaim | `true`    |
| `persistence.storageClass`  | Storage class name          | `""`      |
| `persistence.size`          | PVC size                    | `1Gi`     |
| `persistence.accessModes`   | Access modes                | `[ReadWriteOnce]` |
<!-- markdownlint-enable MD013 MD060 -->

### Environment

<!-- markdownlint-disable MD013 MD060 -->
| Parameter     | Description                | Default            |
|---------------|----------------------------|--------------------|
| `env.TZ`      | Timezone                   | `Europe/Berlin`    |
| `env.PHP_TZ`  | PHP timezone setting       | `Europe/Berlin`    |
<!-- markdownlint-enable MD013 MD060 -->

### Application Configuration

<!-- markdownlint-disable MD013 MD060 -->
| Parameter | Description                                                        | Default |
|-----------|--------------------------------------------------------------------|---------|
| `config`  | `conf.php` content (INI), mounted at `/srv/cfg`; empty = image defaults | `""`    |
<!-- markdownlint-enable MD013 MD060 -->

Without `config` the image's built-in defaults apply: no file uploads and a
10 MiB limit per paste. A custom `config` replaces those defaults and must
contain the `[model]` section, or PrivateBin refuses to start. For example,
to allow attachments:

```yaml
config: |
  ;<?php http_response_code(403); /*
  [main]
  fileupload = true

  [model]
  class = Filesystem

  [model_options]
  dir = PATH "data"
```

The image's nginx and PHP accept requests up to 15 MB. Encryption and
base64 add about a third, so keep `sizelimit` at or below the 10 MiB default
unless those limits are raised as well.

### Health Probes

<!-- markdownlint-disable MD013 MD060 -->
| Parameter                           | Description             | Default                    |
|-------------------------------------|-------------------------|----------------------------|
| `livenessProbe.httpGet.path`        | Liveness probe path     | `/`                        |
| `livenessProbe.httpGet.port`        | Liveness probe port     | `http`                     |
| `livenessProbe.initialDelaySeconds` | Initial delay           | `30`                       |
| `livenessProbe.periodSeconds`       | Probe period            | `10`                       |
| `readinessProbe.httpGet.path`       | Readiness probe path    | `/`                        |
| `readinessProbe.httpGet.port`       | Readiness probe port    | `http`                     |
| `readinessProbe.initialDelaySeconds` | Initial delay          | `10`                       |
| `readinessProbe.periodSeconds`      | Probe period            | `5`                        |
<!-- markdownlint-enable MD013 MD060 -->

For a comprehensive list of all parameters, see `values.yaml`.

## Configuration Notes

### Persistence

By default, the chart creates a PersistentVolumeClaim with `ReadWriteOnce`
access mode and 1Gi capacity. The storage class is unspecified, so the
cluster's default storage class is used. To use a specific storage class,
set `persistence.storageClass` to the desired class name.

`updateStrategy` defaults to `Recreate`: the old pod releases the
`ReadWriteOnce` volume before the new one starts.

### Image Digest Pinning

The chart uses image digest pinning for reproducibility. The `image.tag`
includes both the semantic version and the full SHA256 digest
(see `values.yaml`). This ensures every pull uses the exact same image
bytes, preventing unexpected behavior from upstream image rebuilds.

### Security Context

The chart runs as a non-root user (UID 65534, GID 82) with a read-only root
filesystem. Privilege escalation and privileged mode are disabled.

### Health Checks

Both liveness and readiness probes use HTTP GET checks on the `http` port at the
root path (`/`). The readiness probe is more aggressive (initial delay 10s,
period 5s) than the liveness probe (initial delay 30s, period 10s) to detect
readiness faster while giving the container adequate time to start.

## Upstream References

- PrivateBin: <https://privatebin.info/>
- PrivateBin GitHub: <https://github.com/PrivateBin/PrivateBin>
<!-- markdownlint-disable-next-line MD013 -->
- Chart repository: <https://source.example.com/example-org/helm-charts/-/tree/main/charts/privatebin>
