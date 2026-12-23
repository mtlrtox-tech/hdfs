#!/usr/bin/env python3
"""Optional polling exporter for the HDFS NameNode JMX endpoint.

Alternative to the JMX Prometheus javaagent (config/jmx/hdfs-jmx.yml) for
clusters where you cannot restart daemons to install a javaagent: this
service polls the NameNode's /jmx JSON (Hadoop 3.x: :9870/jmx,
2.x: :50070/jmx) on each Prometheus scrape.

It deliberately emits the *same* metric names as the javaagent config, so
the existing alerts and Grafana dashboard work unchanged in either mode.
Do not scrape both exporters for the same NameNode: you would get
duplicate series (the max()-based alerts tolerate it, but it is noise).
Note this mode is NameNode-only — no per-DataNode metrics.

If the NameNode is unreachable, /metrics still returns 200 with
hdfs_up 0, so HDFSNameNodeJmxUnreachable fires instead of a generic
target-down. Stdlib only, so the image stays tiny and auditable.
"""
import json
import os
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

JMX_URL = os.environ.get("NAMENODE_JMX_URL", "http://host.docker.internal:9870/jmx")
PORT = int(os.environ.get("EXPORTER_PORT", "9123"))
TIMEOUT = float(os.environ.get("JMX_TIMEOUT_SECONDS", "5"))

DAEMON = {"daemon": "NameNode"}

# bean name suffix -> {jmx field: (metric name, help, labels)}
# Metric names match config/jmx/hdfs-jmx.yml exactly.
NAMESYSTEM_FIELDS = {
    "CapacityTotal": ("hdfs_namenode_capacity_total_bytes", "Total HDFS capacity in bytes", {}),
    "CapacityUsed": ("hdfs_namenode_capacity_used_bytes", "Used HDFS capacity in bytes", {}),
    "CapacityRemaining": ("hdfs_namenode_capacity_remaining_bytes", "Remaining HDFS capacity in bytes", {}),
    "BlocksTotal": ("hdfs_namenode_blocks_total", "Total number of blocks", {}),
    "FilesTotal": ("hdfs_namenode_files_total", "Total number of files and directories", {}),
    "UnderReplicatedBlocks": ("hdfs_namenode_under_replicated_blocks", "Blocks below target replication", {}),
    "PendingReplicationBlocks": ("hdfs_namenode_pending_replication_blocks", "Blocks pending replication", {}),
    "MissingBlocks": ("hdfs_namenode_missing_blocks", "Blocks with no live replica", {}),
    "CorruptBlocks": ("hdfs_namenode_corrupt_blocks", "Corrupt blocks", {}),
    "TotalLoad": ("hdfs_namenode_total_load", "Total NameNode load (active xceivers)", {}),
}

# DataNode counts live on FSNamesystemState in current Hadoop; older
# versions also exposed some of them on FSNamesystem, so accept both.
DATANODE_COUNT_FIELDS = {
    "NumLiveDataNodes": ("hdfs_namenode_live_datanodes", "Live DataNodes", {}),
    "NumDeadDataNodes": ("hdfs_namenode_dead_datanodes", "Dead DataNodes", {}),
    "NumStaleDataNodes": ("hdfs_namenode_stale_datanodes", "Stale DataNodes", {}),
    "NumDecommissioningDataNodes": ("hdfs_namenode_decommissioning_datanodes", "Decommissioning DataNodes", {}),
}

FIELD_MAP = {
    "FSNamesystem": {**NAMESYSTEM_FIELDS, **DATANODE_COUNT_FIELDS},
    "FSNamesystemState": DATANODE_COUNT_FIELDS,
    "JvmMetrics": {
        "MemHeapUsedM": ("hdfs_jvm_heap_used_mb", "JVM heap used in MB", DAEMON),
        "MemHeapMaxM": ("hdfs_jvm_heap_max_mb", "JVM heap max in MB", DAEMON),
        "GcCount": ("hdfs_jvm_gc_count_total", "JVM GC count", DAEMON),
        "GcTimeMillis": ("hdfs_jvm_gc_time_ms_total", "JVM GC time in milliseconds", DAEMON),
    },
}

# RPC bean name varies with the RPC port, e.g. RpcActivityForPort8020.
RPC_FIELDS = {
    "CallQueueLength": ("hdfs_rpc_call_queue_length", "RPC call queue length", DAEMON),
    "NumOpenConnections": ("hdfs_rpc_open_connections", "RPC open connections", DAEMON),
    "RpcProcessingTimeAvgTime": ("hdfs_rpc_processing_time_avg_ms", "Average RPC processing time in ms", DAEMON),
    "RpcQueueTimeAvgTime": ("hdfs_rpc_queue_time_avg_ms", "Average RPC queue time in ms", DAEMON),
}


def fetch_jmx(url=JMX_URL, timeout=TIMEOUT):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def bean_suffix(bean):
    """'Hadoop:service=NameNode,name=FSNamesystem' -> 'FSNamesystem'"""
    name = bean.get("name", "")
    return name.rsplit("name=", 1)[-1] if "name=" in name else name


def collect(payload):
    """JMX payload dict -> {metric_name: (value, help, labels)}"""
    metrics = {}
    for bean in payload.get("beans", []):
        suffix = bean_suffix(bean)
        fields = FIELD_MAP.get(suffix)
        if fields is None and suffix.startswith("RpcActivityForPort"):
            fields = RPC_FIELDS
        if not fields:
            continue
        for jmx_field, (metric, help_text, labels) in fields.items():
            value = bean.get(jmx_field)
            if isinstance(value, (int, float)):
                metrics[metric] = (value, help_text, labels)
    return metrics


def render():
    start = time.monotonic()
    lines = [
        "# HELP hdfs_up Whether the NameNode JMX endpoint was reachable (1) or not (0)",
        "# TYPE hdfs_up gauge",
    ]
    try:
        metrics = collect(fetch_jmx())
        lines.append('hdfs_up{component="namenode"} 1')
    except Exception:
        metrics = {}
        lines.append('hdfs_up{component="namenode"} 0')
    for name in sorted(metrics):
        value, help_text, labels = metrics[name]
        label_str = ""
        if labels:
            label_str = "{" + ",".join(f'{k}="{v}"' for k, v in sorted(labels.items())) + "}"
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} gauge")
        lines.append(f"{name}{label_str} {value}")
    duration = time.monotonic() - start
    lines += [
        "# HELP hdfs_exporter_scrape_duration_seconds Time spent polling NameNode JMX",
        "# TYPE hdfs_exporter_scrape_duration_seconds gauge",
        f"hdfs_exporter_scrape_duration_seconds {duration:.6f}",
        "",
    ]
    return "\n".join(lines)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/metrics", "/"):
            body = render().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/healthz":
            body = b"ok\n"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):  # keep container logs quiet
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
