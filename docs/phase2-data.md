# Phase 2 data and provenance

## Source review

| Source | Access and data contract | Suitable uses |
| --- | --- | --- |
| [Google Borg v2](https://github.com/google/cluster-data/blob/master/ClusterData2011_2.md) and [trace schemas](https://github.com/google/cluster-data) | The publisher licenses the data and documentation under CC BY 4.0. The 2011 archive is about 41 GB compressed. Event timestamps are relative to the trace and use trace-specific units. Machine-event records contain timestamps, anonymized machine identifiers, event types and normalized CPU and RAM capacity. | Workload characterization with suitable task-usage subsets, or scheduler event analysis with machine-event subsets. Machine removals describe scheduler events and need independent evidence before use as hardware failure outcomes. |
| [Alibaba Cluster Trace v2018](https://github.com/alibaba/clusterdata/blob/master/cluster-trace-v2018/trace_2018.md) and [official schema](https://github.com/alibaba/clusterdata/blob/master/cluster-trace-v2018/schema.txt) | The publisher documents download paths and checksums. The complete archive is about 48 GB compressed. Machine metadata is listed at about 92 KB compressed. Relative timestamps use seconds; machine IDs are anonymized strings. Some capacity, I/O, memory and network values are normalized. Confirm data-use permission for the specific release before importing. | Workload analysis or forecasting. Preserve normalized units and documented invalid sentinel values. |
| [LANL data at USENIX](https://www.usenix.org/lanl-data) | USENIX documents 22 clusters, machine and node identifiers, outage start/end times and categorized root causes. Its data page attributes public release to LANL. The linked archive could not be retrieved during verification. Exact size and explicit redistribution terms remain unverified. | Genuine operator-recorded outage analysis. A predictive training set needs pre-outage observations, trustworthy joins and a defined lead time. |

Administrators use **Dataset Management** to import verified, bounded official subsets with source URL, release, license, attribution and extraction notes. The registry keeps curated public sources separate from personal device data. Built-in research links document provenance. The application has no runtime dataset download dependency.

The local registry contains the verified Google Borg 2011 machine-events file, version 1. The [official compressed file](https://storage.googleapis.com/clusterdata-2011-2/machine_events/part-00000-of-00001.csv.gz) is 347,211 bytes. Import preserves the publisher's compressed bytes and adds column headings to the inspection table. Its SHA-256 is `fc44b8d2b33a96a261382488789855be7a0ce338888c99930ff45cb592249664`. Both raw and processed versions contain 37,780 rows. Use `python manage.py import_borg_events <path-to-csv.gz> --owner <admin-username> --prepare` to recreate the registry entry on another installation.

## Storage, preprocessing and features

- Each dataset has an owner, scope and immutable version history. Raw version storage keeps original uploads and a canonical Parquet table. Processed artifacts have their own Parquet bytes, checksum, job configuration and fitted parameters.
- The import limit is 8 MiB and 50,000 rows per version. Scalar CSV, JSON records and Parquet are supported. Saved captures preserve measured scalar values and workload context. The process monitor shows opt-in process details separately from scalar exports.
- Preprocessing validates the table, removes exact duplicates, flags physical-range violations, parses timestamps and optionally aligns them to the right edge of a time bucket. Set the correct timestamp unit for the source. Epoch-shaped timestamps from relative traces are used as relative axes.
- Temporal windows respect the selected entity and restart after a timestamp gap. Recent forward fill is available for known gauge metrics and uses only an earlier valid reading. Missing-value indicators survive fill. Numeric observations outside the training IQR envelope are flagged and retained.
- Standard scores and outlier thresholds are fitted on chronological training rows. Validation rows use those stored parameters. The same `preprocessing.pipeline.transform` function accepts fitted settings for future inference. Provide the trailing context needed by the configured window when processing live samples.
- Generated features include rolling utilization mean and standard deviation, causal lags, per-second trends, observed resource decreases, missingness and uninterrupted-series duration. Their schema version and descriptions are available on the processed version page.

## Phase 3 targets

Choose a target with a measurable outcome and horizon. Memory-pressure studies can record future available RAM relative to installed RAM and document the operating system's pressure signal. Workload response-time studies need independent latency measurements. Hardware failure studies need independently verified outages, their onset time and valid pre-event observations. Keep household device telemetry, normalized public cluster traces and historical outage records separate until their units, time bases, population and target semantics have been reconciled. Validate across time and device boundaries.

## API and event contracts

`POST /api/v1/devices/<device_id>/telemetry/` accepts up to 12 samples or an empty heartbeat, with an enrollment token in the Authorization header. The route supplies the device ID. Every stored sample includes that ID, the collector stream UUID, sequence, UTC timestamp, schema version, metric values, canonical units and availability. Stream UUID and sequence make retries idempotent for that device.

`GET /api/v1/monitoring/devices/<device_id>/` and `/ws/monitoring/<device_id>/` require a valid owner session. The WebSocket sends an initial snapshot and updates when the stored snapshot changes. Cached or missing readings and heartbeat state have separate status indicators.

Pipeline events record event ID, correlation ID, device ID when applicable, source, destination, UTC timestamp, stage, status, duration and a fixed metadata allowlist. The pipeline page and `GET /api/v1/monitoring/events/` show events scoped to the account. Start the monitoring worker to process jobs and emit offline transitions. Raw telemetry defaults to seven days of retention and pipeline events to fourteen days. Saved dataset artifacts have independent lifetimes until deletion.
