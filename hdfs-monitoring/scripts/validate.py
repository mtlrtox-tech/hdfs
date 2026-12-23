#!/usr/bin/env python3
"""Offline validation for the HDFS monitoring stack.

Parses all YAML/JSON and cross-checks that every hdfs_* metric used by
alerts/dashboard is produced by the JMX exporter rules or a recording
rule. Does not replace `docker compose config` / `promtool check`.
"""
import json
import pathlib
import re
import sys

try:
    import yaml
except ImportError:
    sys.exit("PyYAML required: pip install pyyaml")

ROOT = pathlib.Path(__file__).resolve().parent.parent
errors = []

yaml_files = sorted(ROOT.rglob("*.yml")) + sorted(ROOT.rglob("*.yaml"))
parsed = {}
for f in yaml_files:
    try:
        parsed[f] = yaml.safe_load(f.read_text())
    except Exception as e:  # noqa: BLE001
        errors.append(f"{f.relative_to(ROOT)}: YAML parse failed: {e}")

json_files = sorted(ROOT.rglob("*.json"))
for f in json_files:
    try:
        json.loads(f.read_text())
    except Exception as e:  # noqa: BLE001
        errors.append(f"{f.relative_to(ROOT)}: JSON parse failed: {e}")

# Metrics the JMX agent will export.
jmx = parsed.get(ROOT / "config/jmx/hdfs-jmx.yml") or {}
produced = {r["name"] for r in jmx.get("rules", []) if "name" in r}

# Recording rules also produce metrics (names contain ':').
alerts_text = (ROOT / "config/prometheus/alerts/hdfs.yml").read_text()
produced |= set(re.findall(r"record:\s*(\S+)", alerts_text))

# Polling-exporter-only metrics (hdfs_up drives HDFSNameNodeJmxUnreachable;
# it intentionally does not exist in javaagent mode).
polling_only = {"hdfs_up", "hdfs_exporter_scrape_duration_seconds"}
produced |= polling_only

# Metrics referenced by alerts + dashboard.
dashboard_text = (ROOT / "config/grafana/dashboards/hdfs-overview.json").read_text()
referenced = set(re.findall(r"\bhdfs[:_][a-z0-9_:]+\b", alerts_text + dashboard_text))
# Alert names (HDFS...) and annotation text are not metrics; the regex
# above only matches lowercase hdfs_*/hdfs:* identifiers.
missing = sorted(m for m in referenced if m not in produced)
if missing:
    errors.append(f"metrics referenced but not produced by JMX/recording rules: {missing}")

# The optional polling exporter must emit the same metric names as the
# javaagent, or alerts/dashboard silently differ between the two modes.
exporter_text = (ROOT / "hdfs-exporter/exporter.py").read_text()
emitted = set(re.findall(r'"(hdfs_[a-z0-9_]+)"', exporter_text))
extra = sorted(emitted - produced - polling_only)
if extra:
    errors.append(f"polling exporter emits metrics the JMX rules do not: {extra}")

# Compose sanity: required services and no 'latest' tags.
compose = parsed.get(ROOT / "docker-compose.yml") or {}
services = compose.get("services", {})
for svc in ("prometheus", "alertmanager", "grafana"):
    if svc not in services:
        errors.append(f"docker-compose.yml: missing service {svc}")
for name, svc in services.items():
    image = str(svc.get("image", ""))
    if ":" not in image or image.endswith(":latest"):
        errors.append(f"docker-compose.yml: service {name} image not pinned: {image!r}")

if errors:
    print("FAIL")
    for e in errors:
        print(" -", e)
    sys.exit(1)

print(f"OK: {len(yaml_files)} YAML, {len(json_files)} JSON parsed; "
      f"{len(produced)} metrics produced, {len(referenced)} referenced, all covered; "
      f"compose services: {', '.join(sorted(services))}")
