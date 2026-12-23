#!/usr/bin/env python3
"""Smoke test: exporter.collect() against a realistic NameNode /jmx payload.
Run: python3 test_exporter.py
Metric names must match config/jmx/hdfs-jmx.yml (scripts/validate.py
cross-checks this too).
"""
from exporter import collect

PAYLOAD = {
    "beans": [
        {
            "name": "Hadoop:service=NameNode,name=FSNamesystem",
            "CapacityTotal": 1_000_000_000_000,
            "CapacityUsed": 850_000_000_000,
            "CapacityRemaining": 150_000_000_000,
            "BlocksTotal": 12345,
            "FilesTotal": 6789,
            "UnderReplicatedBlocks": 42,
            "PendingReplicationBlocks": 3,
            "MissingBlocks": 0,
            "CorruptBlocks": 1,
            "TotalLoad": 17,
        },
        {
            "name": "Hadoop:service=NameNode,name=FSNamesystemState",
            "NumLiveDataNodes": 5,
            "NumDeadDataNodes": 1,
            "NumStaleDataNodes": 0,
            "NumDecommissioningDataNodes": 0,
        },
        {
            "name": "Hadoop:service=NameNode,name=JvmMetrics",
            "MemHeapUsedM": 2048.0,
            "MemHeapMaxM": 4096.0,
            "GcCount": 100,
            "GcTimeMillis": 5000,
        },
        {
            "name": "Hadoop:service=NameNode,name=RpcActivityForPort8020",
            "CallQueueLength": 7,
            "NumOpenConnections": 33,
            "RpcProcessingTimeAvgTime": 12.5,
            "RpcQueueTimeAvgTime": 1.5,
        },
        {"name": "Hadoop:service=NameNode,name=SomethingUnrelated", "Foo": 1},
    ]
}


def main():
    m = collect(PAYLOAD)
    assert m["hdfs_namenode_live_datanodes"][0] == 5
    assert m["hdfs_namenode_dead_datanodes"][0] == 1
    assert m["hdfs_namenode_under_replicated_blocks"][0] == 42
    assert m["hdfs_namenode_capacity_used_bytes"][0] == 850_000_000_000
    assert m["hdfs_jvm_heap_used_mb"][0] == 2048.0
    assert m["hdfs_jvm_heap_used_mb"][2] == {"daemon": "NameNode"}
    assert m["hdfs_rpc_call_queue_length"][0] == 7
    assert m["hdfs_rpc_processing_time_avg_ms"][0] == 12.5
    assert "Foo" not in str(m)
    assert collect({"beans": []}) == {}
    print(f"OK: {len(m)} metrics:", ", ".join(sorted(m)))


if __name__ == "__main__":
    main()
