# HDFS monitoring — Prometheus, Alertmanager, Grafana

Draft for review. **No PR has been opened**; see “Sign-off checklist”.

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
```

Why JMX javaagent: it runs inside each HDFS daemon and exports the
Hadoop MBeans (`FSNamesystem`, `FSNamesystemState`, RPC, JVM,
`FSDatasetState`) as Prometheus metrics, with no extra exporter process
to babysit per host. Only the MBeans the dashboard/alerts use are
exported, to bound cardinality.

## What's in here

| Path | Purpose |
|---|---|
| `docker-compose.yml` | Prometheus, Alertmanager, Grafana (+ optional node-exporter profile). Pinned images, localhost-bound ports, named volumes, healthchecks. |
| `config/prometheus/prometheus.yml` | Scrape jobs: `hdfs-namenode`, `hdfs-datanode` via file-SD, plus self-monitoring. |
| `config/prometheus/targets/*.json` | **Placeholder hostnames** — replace with your NameNode/DataNode hosts. File-SD reloads automatically. |
| `config/prometheus/alerts/hdfs.yml` | Recording rule (capacity ratio) + 12 alerts (below). |
| `config/alertmanager/alertmanager.yml` | Severity routing; receivers are commented examples until sign-off. |
| `config/grafana/provisioning/` | Prometheus datasource + dashboard provider, as code. |
| `config/grafana/dashboards/hdfs-overview.json` | 12-panel HDFS Overview dashboard. |
| `config/jmx/hdfs-jmx.yml` | Javaagent config installed on each HDFS host (install steps in its header). |
| `scripts/validate.py` | Offline checks: YAML/JSON parse, metric-name cross-reference between JMX rules, alerts, and dashboard. |

## Alerts

Critical: `HDFSNameNodeDown`, `HDFSNoLiveDataNodes`, `HDFSMissingBlocks`,
`HDFSCapacityCritical` (>92%).
Warning: `HDFSDataNodeDown`, `HDFSDeadDataNodes`, `HDFSCorruptBlocks`,
`HDFSUnderReplicatedBlocks` (>100 for 30m), `HDFSDataNodeFailedVolumes`,
`HDFSCapacityHigh` (>85%), `HDFSNameNodeRpcQueueHigh` (>100 for 10m),
`HDFSJvmHeapHigh` (>90% for 15m).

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
```

Checks every YAML/JSON file parses and that each `hdfs_*` metric named
in alerts/dashboard is actually produced by the JMX rules (or a
recording rule). It does **not** replace `docker compose config`,
`promtool check config`, or a live scrape against a real daemon.

## Assumptions made (correct me at sign-off)

1. HDFS already exists outside this stack; this is monitoring only,
   not an HDFS deployment. Daemons can take a javaagent restart.
2. Possibly HA NameNodes (two placeholder targets); single-NameNode
   works too — delete the second target.
3. Monitoring host can reach every daemon on TCP 9101; firewall that
   port to the Prometheus host only, the exporter has no auth.
4. Grafana/Prometheus stay on localhost / trusted network for now;
   no SSO, TLS, or multi-tenancy in this draft.
5. 15-day Prometheus retention is enough to start.
6. Alert delivery is undecided, so Alertmanager routes to its UI only.
   Nothing pages anyone until a receiver is configured.

## Sign-off checklist (before I open a PR)

- [ ] Repo + target branch for the PR (and where this folder should live in it)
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

Once you approve (with any changes), I'll put this on a branch in the
repo you name, run `docker compose config` + `promtool check` there if
available, and open the PR with this checklist as the description —
flagging the placeholder targets/receiver as the first things to fill in.
