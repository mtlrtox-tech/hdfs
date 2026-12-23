# HDFS monitoring — Prometheus, Alertmanager, Grafana

Merged in PR #3; this follow-up adds an optional polling-exporter mode
and extra alerts (see “Two ways to get NameNode metrics”).
Remaining production TODOs are at the bottom — placeholder targets and
the Alertmanager receiver still need real values.

## Architecture (the whiteboard, in text)

```text
  NameNode(s) ─┐  JMX javaagent :9101/metrics ─┐
  DataNode(s) ─┘  (config/jmx/hdfs-jmx.yml)    │
                                               ▼
                                        ┌────────────┐   alerts   ┌──────────────┐
                                        │ Prometheus │ ─────────► │ Alertmanager │ ──► Slack / email /
                                        │  :9090     │            │  :9093       │     PagerDuty (TBD)
                                        └─────┬──────┘            └──────────────┘
                                              │ PromQL
                                              ▼
                                        ┌────────────┐
                                        │  Grafana   │  HDFS Overview dashboard
                                        │  :3000     │  (provisioned, in git)
                                        └────────────┘
  optional: node_exporter per host (host CPU/disk/network) — profile `host`
            here, or run it on each DataNode host and add targets.
  alternative: hdfs-exporter (profile `polling`) polls NameNode /jmx
            instead of the javaagent — same metric names, NameNode-only.
```
See [WHITEBOARD.md](WHITEBOARD.md) for the same diagram in Mermaid plus
the design decisions.

Why JMX javaagent: it runs inside each HDFS daemon and exports the
Hadoop MBeans (`FSNamesystem`, `FSNamesystemState`, RPC, JVM,
`FSDatasetState`) as Prometheus metrics, with no extra exporter process
to babysit per host. Only the MBeans the dashboard/alerts use are
exported, to bound cardinality.

## Two ways to get NameNode metrics

1. **JMX javaagent (default, recommended):** per-daemon metrics including
   DataNodes, HA-aware. Requires installing the agent and restarting each
   daemon.
2. **Polling exporter (optional, profile `polling`):** `hdfs-exporter/`
   polls the NameNode `/jmx` JSON endpoint — no daemon restart. It emits
   the *same* `hdfs_namenode_*` / `hdfs_rpc_*` / `hdfs_jvm_*` metric names
   as the javaagent config, so alerts and the dashboard work unchanged;
   `scripts/validate.py` enforces that parity. Limitations: NameNode-only
   (no per-DataNode series), and a single NameNode URL (no HA pair).
   Use one mode per NameNode, not both, or you get duplicate series.

To use polling mode:

```bash
# in .env: NAMENODE_JMX_URL=http://<namenode>:9870/jmx   (2.x: :50070)
echo '[{"targets":["hdfs-exporter:9123"],"labels":{"role":"namenode"}}]' \
  > config/prometheus/targets/polling.json
docker compose --profile polling up -d
curl -s localhost:9123/metrics | grep '^hdfs_up'   # 1 = NameNode answered
```

## What's in here

| Path | Purpose |
|---|---|
| `docker-compose.yml` | Prometheus, Alertmanager, Grafana (+ optional node-exporter profile). Pinned images, localhost-bound ports, named volumes, healthchecks. |
| `config/prometheus/prometheus.yml` | Scrape jobs: `hdfs-namenode`, `hdfs-datanode` via file-SD, plus self-monitoring. |
| `config/prometheus/targets/*.json` | **Placeholder hostnames** — replace with your NameNode/DataNode hosts. File-SD reloads automatically. |
| `config/prometheus/alerts/hdfs.yml` | Recording rule (capacity ratio) + 15 alerts (below). |
| `config/alertmanager/alertmanager.yml` | Severity routing; receivers are commented examples until sign-off. |
| `config/grafana/provisioning/` | Prometheus datasource + dashboard provider, as code. |
| `config/grafana/dashboards/hdfs-overview.json` | 12-panel HDFS Overview dashboard. |
| `config/jmx/hdfs-jmx.yml` | Javaagent config installed on each HDFS host (install steps in its header). |
| `hdfs-exporter/` | Optional polling exporter (profile `polling`) + smoke test. Same metric names as the javaagent. |
| `WHITEBOARD.md` | Architecture diagram (Mermaid) and design decisions. |
| `scripts/validate.py` | Offline checks: YAML/JSON parse, metric-name cross-reference between JMX rules, polling exporter, alerts, and dashboard. |

## Alerts

Critical: `HDFSNameNodeDown`, `HDFSNameNodeJmxUnreachable` (polling mode,
`hdfs_up == 0` for 1m), `HDFSNoLiveDataNodes`, `HDFSMissingBlocks` (2m),
`HDFSCapacityCritical` (>92% for 5m).
Warning: `HDFSDataNodeDown`, `HDFSDeadDataNodes`, `HDFSCorruptBlocks`,
`HDFSUnderReplicatedBlocks` (>100 for 30m), `HDFSDataNodeFailedVolumes`,
`HDFSCapacityHigh` (>85%), `HDFSNameNodeRpcQueueHigh` (>100 for 10m),
`HDFSNameNodeRpcLatencyHigh` (avg >500ms for 10m), `HDFSJvmHeapHigh`
(>90% for 15m), `HostDiskSpaceLow` (root fs <15% free, needs node-exporter).

NameNode gauges use `max()` so an HA pair doesn't double-count.
Thresholds are starting points — see sign-off checklist.

## Run it

Prereqs: Docker with Compose v2, and the JMX javaagent running on each
HDFS daemon (header of `config/jmx/hdfs-jmx.yml` has the exact
`hadoop-env.sh` lines; verify with `curl <host>:9101/metrics`).

```bash
cp .env.example .env        # set GRAFANA_ADMIN_PASSWORD
# edit config/prometheus/targets/namenode.json and datanode.json
docker compose config       # sanity-check the rendered config
docker compose up -d
docker compose ps           # wait for healthy
```

- Grafana: <http://localhost:3000> (admin user from `.env`) → folder
  **HDFS → HDFS Overview**
- Prometheus: <http://localhost:9090> → Status → Targets (all `up`),
  Alerts (rules loaded, none firing on a healthy cluster)
- Alertmanager: <http://localhost:9093>

Optional host metrics for this machine: `docker compose --profile host up -d`.

Reload Prometheus config/rules without restart:
`curl -X POST localhost:9090/-/reload`

## Validate without Docker

```bash
python3 scripts/validate.py
python3 hdfs-exporter/test_exporter.py
```

Checks every YAML/JSON file parses, that each `hdfs_*` metric named
in alerts/dashboard is actually produced by the JMX rules (or a
recording rule), and that the polling exporter emits no metric names
the javaagent does not (mode parity). It does **not** replace `docker compose config`,
`promtool check config`, or a live scrape against a real daemon.

## Assumptions

1. HDFS already exists outside this stack; this is monitoring only,
   not an HDFS deployment. Daemons can take a javaagent restart — or
   use polling mode for the NameNode if they cannot (DataNode metrics
   still need the javaagent).
2. Possibly HA NameNodes (two placeholder targets); single-NameNode
   works too — delete the second target.
3. Monitoring host can reach every daemon on TCP 9101; firewall that
   port to the Prometheus host only, the exporter has no auth.
4. Grafana/Prometheus stay on localhost / trusted network for now;
   no SSO, TLS, or multi-tenancy in this draft.
5. 15-day Prometheus retention is enough to start.
6. Alert delivery is undecided, so Alertmanager routes to its UI only.
   Nothing pages anyone until a receiver is configured.

## Remaining before production

- [ ] Real NameNode/DataNode hostnames; HA or single NameNode?
- [ ] Alert receiver: Slack channel, email, PagerDuty, or webhook?
      Who gets `critical` vs `warning`?
- [ ] Thresholds OK? Especially under-replicated blocks (count vs
      ratio), capacity 85/92%, RPC queue 100 vs your handler count.
- [ ] Grafana auth: local admin for now, or SSO/LDAP from day one?
      Who may view/edit dashboards?
- [ ] Retention / disk budget for Prometheus; remote-write to
      long-term storage (Thanos/Mimir/etc.) now or later?
- [ ] Image versions pinned here are known-good, not necessarily
      latest — bump to your standard versions / add Renovate?
- [ ] node_exporter on every HDFS host in scope for this PR, or follow-up?

Placeholder targets and the missing Alertmanager receiver are the first
things to fill in — until then this stack runs and graphs, but pages
nobody.
