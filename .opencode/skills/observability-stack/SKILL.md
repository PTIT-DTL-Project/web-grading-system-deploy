---
name: observability-stack
description: Lite observability stack for this project - kube-prometheus-stack (Prometheus + Grafana) and Tempo traces on k3s, sized for an 8 GB RAM box. Use when installing/updating deploy/observability/, wiring Spring Boot services to OTLP/Prometheus, debugging missing metrics or traces, Tempo OOMKills, Grafana redirects, Prometheus 401 scrape errors, or reviewing observability resource usage.
---

# Observability stack (k3s, 8 GB RAM)

All components live in the `observability` namespace. Deploy docs:
`deploy/observability/README.md`; architecture (Vietnamese):
`docs/observability/README.md`.

## 1. Components (Lite)

| Component | Helm chart | Purpose |
|---|---|---|
| Prometheus | prometheus-community/kube-prometheus-stack | Pulls `/actuator/prometheus` every 30 s, 3-day retention |
| Grafana | prometheus-community/kube-prometheus-stack | UI; Prometheus + Tempo datasources |
| Tempo | grafana-community/tempo 2.4.0 (app 2.10.8) | Trace storage, OTLP 4317/4318, 24 h retention, metrics-generator |

NOT deployed: Loki, Mimir, Alloy, Pyroscope, node-exporter,
kube-state-metrics, Alertmanager. Do not add them back on this box.

Gating keys are **camelCase**: `nodeExporter.enabled`, `kubeStateMetrics.enabled`.
The currently pinned kube-prometheus-stack chart is 92.11.0; its values use
these dependency-condition keys. Older kebab-case blocks (`prometheus-node-exporter`,
`kube-state-metrics`) were silently ignored in the previous chart configuration,
leaving both workloads running on the node. Confirm the pinned chart after any
upgrade with `helm template ... | grep -c 'kind: DaemonSet'` (must be 0), not
just by inspecting the values file.

Data paths:
- Metrics: Prometheus -> pod SD in `web-grading` -> app label + port filter.
- Traces: service -> OTLP/HTTP -> `tempo.observability.svc.cluster.local:4318`.
- Logs: stdout only; no aggregation.

## 2. Install / uninstall

```bash
cd deploy/observability
cp .env.observability.example .env.observability   # set GRAFANA_ADMIN_PASSWORD
./install.sh     # preflight leftovers + Tempo + kube-prometheus-stack + ingress
./uninstall.sh   # helm uninstall monitoring/tempo; PVCs kept
```

- Env file is REQUIRED.
- Charts are pulled as OCI artifacts: `oci://ghcr.io/grafana/helm-charts/tempo`
  and `oci://ghcr.io/prometheus-community/charts/kube-prometheus-stack`. No
  `helm repo add` is needed, and each release is retried 3x.
  NEVER switch back to `grafana/tempo` / `prometheus-community/...` repo refs:
  those resolve to `github.com/*/helm-charts/releases/download/...`, which
  intermittently returns **504 Gateway Timeout** (seen 2026-11-08, edge
  `southeastasia`) and aborts the install. If installing by hand, use the same
  `oci://` reference + `--version`.
- Values live in `charts/tempo-values.yaml` and
  `charts/kube-prometheus-stack-values.yaml`.
- Grafana datasources are declared explicitly in `grafana.additionalDataSources`
  (Prometheus: uid `prometheus`, `isDefault: true`; Tempo: uid `tempo`) with
  `grafana.sidecar.datasources.defaultDatasourceEnabled: false`. The chart's own
  provisioning also emits an **Alertmanager** datasource even when
  `alertmanager.enabled: false`, i.e. a dead datasource in the UI. Never rely on
  it; keep exactly these two entries.
- The datasource ConfigMap is consumed by a **direct mount**, not the
  k8s-sidecar: `grafana.forceDeployDatasources: true` +
  `grafana.sidecar.datasources.enabled: false` +
  `grafana.extraConfigmapMounts` mounting
  `'{{ .Release.Name }}-kube-prometheus-grafana-datasource'` (`subPath:
  datasource.yaml`) at `/etc/grafana/provisioning/datasources/datasource.yaml`.
  The sidecar writes the file after Grafana has read the directory, so a fresh
  install can end up with an empty datasource list; the mount is read at
  container start. Trade-off: `subPath` is not hot-reloaded, so after editing
  `additionalDataSources` run
  `kubectl -n observability rollout restart deploy/monitoring-grafana`.
  `install.sh` applies values but does not exec into Grafana to verify the mounted file; verify the Grafana datasource list after install.
- `install.sh` warns about leftover releases (loki/mimir/alloy/pyroscope) in
  the namespace; those keep using RAM and must be uninstalled manually.

## 3. Chart-schema gotchas

`grafana.ini` (kube-prometheus-stack) is rendered as INI sections of flat
key/value pairs. Nested maps are printed as Go values: `auth: { anonymous: {
  enabled: false } }` becomes `anonymous = map[enabled:false]`, an unknown option
Grafana ignores. Write `auth.anonymous: { enabled: false }` instead. After any
values change, `helm template ... | grep 'map\['` must return nothing.

Tempo:

- **Chart 2.x renders config from the `tempo.*` keys. Never add a root-level
  `config:` block.** A root `config: |` makes the chart ignore every `tempo.*`
  key (probes, resources, metricsGenerator) without any error. Source of truth:
  `charts/tempo-values.yaml`.
- **CRITICAL: HTTP server port must be 3200.** Chart default is 3100 (legacy
  Loki port). Grafana datasource expects 3200. Probes must also target 3200
  (`tempo.livenessProbe` / `tempo.readinessProbe`); chart 1.x probes pointed at
  3100 and crash-looped the pod. The Tempo image lacks `cat`, so verify the
  runtime listener from logs:
  `kubectl logs -n observability tempo-0 --tail=50 | grep 'listening on addresses'`
  → expect `http=[::]:3200`.
- `tempo.streamOverHttpEnabled: true` is mandatory for Grafana streaming
  TraceQL. Without it port 3200 answers HTTP/1.1 and Grafana logs
  `http2: frame too large ... looked like an HTTP/1.1 header`. Verify with
  `curl --http2-prior-knowledge http://127.0.0.1:3200/ready` → HTTP/2 200.
- Traces Drilldown "Span rate" needs the metrics-generator, not just traces.
  Required config:
  `tempo.metricsGenerator.enabled: true`,
  `tempo.metricsGenerator.processor.{span_metrics,service_graphs,local_blocks}`,
  `tempo.metricsGenerator.processor.local_blocks.flush_to_storage: true`,
  `tempo.overrides.defaults.metrics_generator.processors:
  [service-graphs, span-metrics, local-blocks]`, and a `remoteWriteUrl` pointing
  at the Prometheus service (`...:9090/api/v1/write`). Missing
  `processors`/`local-blocks` produces `localblocks processor not found` or
  "No data" in Drilldown.
- Metrics-generator WAL must NOT share the trace WAL: use
  `/var/tempo/generator/wal`.
- Image and resources MUST be under `tempo.*`
  (`tempo.repository`, `tempo.tag`, `tempo.resources`). Top-level `image:` or
  `resources:` are silently ignored by grafana/tempo.
- `tempo.memBallastSizeMbs: 0` is mandatory. Tempo 2.x defaults to 1024 MB,
  which is larger than the container limit -> OOMKill loop.
- `GOMEMLIMIT` via `tempo.extraEnv` keeps the Go heap in bounds (800MiB with a
  1Gi limit; local-blocks holds traces in RAM before cutting blocks).
- Service ports (3200 + OTLP 4317/4318) are auto-derived from the container; do
  not hand-maintain a `service.ports` block.

## 4. Prometheus scrape rules

The `backend-services` job discovers pods in `web-grading` and keeps only:
- `__meta_kubernetes_pod_label_app` in the six service names;
- phase Running and `__meta_kubernetes_pod_ready=true`;
- container ports `8080|8081|8082|8083|8084|8086`.

NEVER add `bearer_token_file` or `tls_config` to this job. They authenticate
the scrape request to the target pod. `api-gateway` is an OAuth2 resource
server, so an invalid Bearer token produces 401 before `permitAll()` on
`/actuator/prometheus` applies. The ServiceAccount token is only for the
Kubernetes API used by service discovery.

k3s control-plane scrapers (`kubeControllerManager`, `kubeScheduler`,
`kubeProxy`, `kubeEtcd`) are disabled: k3s runs those components inside the
server process. cAdvisor is scraped every 30 s, not the chart default 10 s.

## 5. Spring Boot integration (Boot 4.x)

Dependencies: `spring-boot-starter-opentelemetry` and
`spring-boot-starter-actuator`.

```yaml
management:
  endpoints:
    web:
      exposure:
        include: health,info,prometheus
  tracing:
    sampling:
      probability: ${OTEL_TRACES_SAMPLING_PROBABILITY:1.0}
  opentelemetry:
    tracing:
      export:
        otlp:
          endpoint: ${OTLP_TRACES_ENDPOINT:http://tempo.observability.svc.cluster.local:4318/v1/traces}
  otlp:
    metrics:
      export:
        enabled: false   # Prometheus pulls; do not also push to Tempo
logging:
  pattern:
    level: "%5p [${spring.application.name:},%X{traceId:-},%X{spanId:-}]"
```

- Verified against Spring Boot 4.1.0 configuration metadata (inspect
  `META-INF/spring-configuration-metadata.json` in
  `spring-boot-micrometer-tracing*` / `spring-boot-opentelemetry`):
  - traces endpoint: `management.opentelemetry.tracing.export.otlp.endpoint`,
    value is the FULL url including `/v1/traces`.
  - export toggles: `management.tracing.export.enabled` (default true) and
    `management.tracing.export.otlp.enabled` (default true).
  - metrics OTLP stays at `management.otlp.metrics.export.*` and `enabled`
    defaults to **true**. There is no `management.opentelemetry.metrics.*`
    equivalent: writing that name is silently ignored and the push returns.
  - deprecated at ERROR: `management.tracing.enabled` ->
    `management.tracing.export.enabled`, and `management.otlp.tracing.*` ->
    `management.opentelemetry.tracing.export.otlp.*`.
  - `management.tracing.sampling.probability` defaults to **0.1**, hence the
    explicit `${OTEL_TRACES_SAMPLING_PROBABILITY:1.0}`.
- Unknown `management.*` keys are dropped silently, so a typo stops trace
  export without any startup error. All six services must declare the SAME
  management block; diff them before shipping (`grep -A30 '^management:'`).
- **There is no `management.tracing.web.exclude-patterns` in Boot 4.1.** It is
  absent from `META-INF/spring-configuration-metadata.json` in every Boot /
  Micrometer jar, so declaring it is a silent no-op and `/actuator/*` keeps
  producing spans. Exclude actuator at observation level instead: register an
  `ObservationPredicate` bean that returns `false` for
  `ServerRequestObservationContext` whose carrier path starts with `/actuator`
  (use the reactive context in api-gateway, the servlet context in the other
  five services). `ObservationPredicate` runs before the span is created, so
  the trace never reaches Tempo.
- **Gateway span names are set by conventions, not by `ObservationHandler`.**
  At stop, `SimpleObservation` calls `convention.getContextualName(context)`
  again and overwrites any contextual name set in `onStart`. To rename the
  gateway client span, replace the `GatewayObservationConvention` bean; to
  rename the root server span (`http get` when no path pattern is resolved),
  replace the `ServerRequestObservationConvention` bean. Build names from the
  route's `Path` predicate patterns (bounded cardinality), never from the raw
  path that contains ids.
- Micrometer MDC keys are `traceId`/`spanId` (camelCase, written by
  `Slf4JEventListener` in `micrometer-tracing-bridge-otel`); `trace_id`/`span_id`
  render as empty fields. Logs are plain stdout, nothing parses the MDC.
- Do not add `io.pyroscope:agent`; Pyroscope is not deployed.

## 6. Verify and debug

```bash
kubectl get pods -n observability
kubectl -n observability describe pod tempo-0        # Last State = OOMKilled?
kubectl -n web-grading port-forward deploy/api-gateway 8080:8080
curl -s http://localhost:8080/actuator/prometheus | head
kubectl -n observability port-forward svc/monitoring-kube-prometheus-prometheus 9090:9090
# http://localhost:9090/targets -> job backend-services
kubectl -n observability port-forward svc/tempo 3200:3200
curl -s "http://localhost:3200/api/search?limit=5"
```

Symptom map:
- Grafana Tempo "frame too large / HTTP/1.1 header" -> `streamOverHttpEnabled`
  missing (chart 2.x rejects gRPC on port 3200 while the plugin always dials the
  datasource URL). Do not add `grpc.address`.
- Drilldown "Span rate: No data" or `localblocks processor not found` ->
  metrics-generator processors (needs `local-blocks`) or remote-write URL.
- api-gateway spans named `http get` / `HTTP GET` -> custom
  `ServerRequestObservationConvention` + `GatewayObservationConvention`, see §5.
- Tempo restarting -> ballast not 0, or resources at wrong YAML level.
- `up{service="api-gateway"} == 0` with 401 -> bearer token in scrape config.
- Grafana redirect/login loop -> `server.domain`/`root_url` mismatch or
  `serve_from_sub_path: true` while ingress routes `/`.
- Service metrics missing -> wrong `app` label, not Ready, or port outside the
  scrape regex.
- Datasource missing in Grafana -> the datasource ConfigMap must carry
  `grafana_datasource: "1"` and the `grafana-sc-datasources` sidecar must be
  Ready.
- No traces -> OTLP endpoint wrong/typo'd (unknown key is dropped silently),
  Tempo down, or sampling 0.
- Node lag after install -> check leftover Helm releases and
  `kubectl get events -A --sort-by=.lastTimestamp`.

## 7. 8 GB budget

Observability requests ~0.95Gi, limits ~2.75Gi (Prometheus 256Mi/768Mi, Grafana
384Mi/768Mi, Tempo 256Mi/1Gi, prometheus-operator 64Mi/256Mi). Remaining RAM is
shared with k3s (~1.4Gi), ArgoCD (~0.55Gi request after tuning), Keycloak
(384Mi/768Mi), RustFS (128Mi/512Mi), Kafka UI (128Mi/512Mi), six services
(~1.75Gi request for 7 pods), and the executor's TWO dind sidecars (512Mi
request / 2Gi limit). Measured baseline before tuning: ~6.7Gi of 7.6Gi usable;
target after tuning: ~6.1-6.3Gi (~1.3-1.5Gi headroom).

Hard rule: every workload on this node declares requests/limits. An unbounded
container is the one kubelet cannot evict in the right order, and a JVM without
a memory limit sizes its heap against the whole 7.6Gi host — Keycloak sat at
~0.8-1.2Gi for exactly that reason until it got `limits.memory: 768Mi` plus
`JAVA_OPTS_APPEND="-XX:MaxRAMPercentage=60 -XX:InitialRAMPercentage=20 -Xss512k"`.
Do NOT add `-XX:+UseSerialGC`: Keycloak/JVM already selects a collector, and
forcing another causes startup failure `Multiple garbage collectors selected`.

Where the savings are (do not raise these three observability limits):

1. `config-services/executor-service/values-stg.yaml`: `replicaCount: 2` is
   REQUIRED (parallel grading; one pod restarting must not remove grading
   capacity). Each replica costs app 512Mi + dind 1Gi limit, and that cost is
   not cuttable. Instead the chart sets
   `strategy.rollingUpdate: {maxSurge: 0, maxUnavailable: 1}` so an image bump
   never schedules a THIRD executor pod (~500Mi of real RAM) on the tight node.
   `dev-scale.sh executor-service on 1` exists only as a temporary local-dev
   move, never as the committed default.
2. `deploy/install-argocd.sh`: scales `argocd-notifications-controller` and
   `argocd-applicationset-controller` to 0 (unused: apps are static manifests,
   no notification templates) and sets limits on controller / repo-server /
   server / redis / dex, because upstream `install.yaml` ships none.
3. Keycloak + RustFS + Kafka UI now have bounded limits; Kafka UI request was
   lowered to 128Mi (a request reserves scheduling space, it does not cap RSS).

Optional, when still short: disable k3s metrics-server (`--disable=metrics-server`
in `/etc/rancher/k3s/config.yaml`, ~40Mi), scale `kafka-ui` to 0 between demos
(~250Mi), lower `OTEL_TRACES_SAMPLING_PROBABILITY` to 0.1-0.2, or run
`setup_without_observability.sh` when only business flows are needed.

## 8. Deploy YAML documentation

When a request asks to explain observability deployment YAML, update the canonical
Vietnamese reference `docs/deploy/06-ha-tang-dung-chung.md` and link from
`docs/deploy/02-danh-muc-file.md` / `docs/deploy/README.md` where appropriate.
Explain the actual repository files, not generic Helm concepts:

- Distinguish Helm values (`charts/*-values.yaml`), Kubernetes manifests
  (`manifests/`), copy/merge templates (`templates/`), and scripts that consume
  them. State which files are automatically applied and which are examples only.
- Walk through each top-level block and meaningful nested key in
  `kube-prometheus-stack-values.yaml` and `tempo-values.yaml`, including
  resource requests vs limits, PVCs, scrape/relabel flow, datasource provisioning,
  probes, retention and remote-write dependencies.
- Explain chart/version/release/namespace values from `install.sh`; check
  `uninstall.sh` for PVC/Ingress deletion semantics and avoid claiming values are
  consumed when script does not read them (e.g. `GRAFANA_DOMAIN` only affects the
  printed URL unless rendered elsewhere).
- Document `application-observability.yaml` as a template, not an applied
  manifest; distinguish illustrative `server.port`/service-name values from the
  observability block to merge.
- Explain Ingress host → service name/port and synchronize with Grafana
  `domain`/`root_url` and external DNS/tunnel; don't imply the script renders
  values files or routes automatically beyond its actual commands.
- After changes, validate YAML and render the pinned Helm chart where available;
  inspect generated names/selectors and ensure chart-schema keys (especially
  dependency conditions) still work. Never print secrets while testing.
