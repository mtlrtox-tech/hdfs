# HDFS monitoring — whiteboard

```mermaid
flowchart LR
    subgraph HDFS["Your HDFS cluster (existing)"]
        NN["NameNode(s)<br/>JMX javaagent :9101<br/>or web UI /jmx :9870"]
        DN["DataNode(s)<br/>JMX javaagent :9101"]
        NN -.->|heartbeats / block reports| DN
    end

    EXP["hdfs-exporter :9123<br/>(optional, profile polling)<br/>polls NameNode /jmx →<br/>same metric names as javaagent"]
    NODE["node-exporter :9100<br/>(optional, profile host)<br/>host CPU / disk / memory"]
    PROM["Prometheus :9090<br/>file-SD targets · 15d retention<br/>recording rule + 15 alerts"]
    AM["Alertmanager :9093<br/>severity routing · inhibition"]
    GRAF["Grafana :3000<br/>provisioned datasource +<br/>'HDFS Overview' dashboard"]
    DEST["Slack / PagerDuty / email<br/>⚠️ TODO: pick receiver"]

    NN -->|"scrape /metrics (javaagent mode)"| PROM
    DN -->|"scrape /metrics"| PROM
    NN -->|"GET /jmx (polling mode)"| EXP
    EXP -->|"scrape /metrics"| PROM
    NODE -->|"scrape /metrics"| PROM
    PROM -->|firing alerts| AM
    AM --> DEST
    PROM -->|PromQL| GRAF
```

## Design decisions

1. **Javaagent first, polling as fallback.** The JMX Prometheus javaagent
   inside each daemon gives per-DataNode and HA-aware metrics. Where a
   daemon restart isn't possible, the polling exporter reads the NameNode
   `/jmx` JSON instead and emits identical metric names, so alerts and the
   dashboard don't care which mode produced the data
   (`scripts/validate.py` enforces the parity). One mode per NameNode —
   scraping both duplicates series.
2. **HDFS stays external.** This stack monitors an existing cluster; it
   does not run HDFS. Targets are file-SD JSON so host lists change
   without restarting Prometheus.
3. **Localhost-only ports**, pinned images, named volumes, healthchecks.
   Front with a reverse proxy + auth/TLS before exposing beyond the host.
   Firewall the javaagent port (9101) to the Prometheus host — it has no
   auth.
4. **Alert thresholds are starting points**: capacity 85%/92%, missing
   blocks 2m, dead DataNodes 10m, under-replicated >100 for 30m, RPC
   queue >100, RPC latency avg >500ms, heap >90%, host disk <15% free.
   Tune to cluster size and handler counts.
5. **Alert destination is still a placeholder.** Alertmanager routes
   critical vs. warning with inhibition rules, but both receivers are
   commented examples until a destination is chosen — nothing pages
   anyone yet.

## Still open

- [ ] Real NameNode/DataNode hostnames in `config/prometheus/targets/`
      (currently `*.example.com` placeholders); HA or single NameNode?
- [ ] Alert receiver: Slack channel, PagerDuty, email, or webhook?
      Who gets `critical` vs `warning`?
- [ ] Grafana auth: local admin, or SSO/LDAP?
- [ ] Retention/disk budget; remote-write to long-term storage later?
- [ ] node_exporter on every HDFS host, or monitoring host only?
