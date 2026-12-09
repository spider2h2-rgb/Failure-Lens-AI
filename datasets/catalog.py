GOOGLE_TRACE = (
    "Google Borg traces",
    "https://github.com/google/cluster-data",
    "CC BY 4.0",
)

SOURCES = (
    {"name": GOOGLE_TRACE[0], "url": GOOGLE_TRACE[1], "license": GOOGLE_TRACE[2],
     "summary": "Official workload traces. Import a small, attributed CSV or Parquet subset. Workload status does not establish hardware failure."},
    {"name": "Alibaba Cluster Trace v2018", "url": "https://github.com/alibaba/clusterdata/tree/master/cluster-trace-v2018",
     "summary": "Official download and schema. The complete archive is about 48 GB. Confirm data-use rights for the selected release before importing."},
    {"name": "LANL outages", "url": "https://www.usenix.org/lanl-data",
     "summary": "Genuine historical HPC outage records. Confirm the archive's availability and terms before importing."},
)
