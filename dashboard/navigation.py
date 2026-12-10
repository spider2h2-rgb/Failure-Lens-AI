def dashboard_route(user):
    return "dashboard:admin" if user.is_platform_admin else "dashboard:user"


ADMIN_SECTIONS = (
    ("Overview", (
        ("", "Dashboard Overview", "layout-dashboard"),
        ("platform-analytics", "Platform Analytics", "chart-column"),
    )),
    ("Management", (
        ("users", "User Management", "users"), ("devices", "Device Management", "laptop"),
        ("contact-messages", "Contact Messages", "mail"),
    )),
    ("Data Engineering", (
        ("datasets", "Dataset Management", "database"), ("raw-data", "Raw Data Explorer", "table"),
        ("data-quality", "Data Quality", "list-checks"), ("preprocessing", "Data Preprocessing", "filter"),
        ("feature-engineering", "Feature Engineering", "layers"),
    )),
    ("Artificial Intelligence", (
        ("ml-training", "Machine Learning Training", "chart-no-axes-combined"),
        ("dl-training", "Deep Learning Training", "brain-circuit"),
        ("models", "Model Registry", "boxes"), ("model-comparison", "Model Comparison", "columns-2"),
        ("decision-engine", "Adaptive Decision Engine", "workflow"),
        ("ai-agents", "AI Agent Management", "sparkles"),
    )),
    ("Operations", (
        ("pipeline", "Live Intelligence Pipeline", "activity"), ("incidents", "Incident Management", "flag"),
        ("approvals", "Action Approval Center", "shield-check"), ("performance", "Performance Analytics", "gauge"),
        ("logs", "System Logs", "scroll-text"), ("audit", "Security and Audit", "lock-keyhole"),
    )),
)

USER_MONITORING_SUBLINKS = (
    ("monitoring", "Live Overview", "activity"),
    ("cpu", "CPU", "cpu"),
    ("memory", "Memory", "memory-stick"),
    ("gpu", "GPU", "monitor"),
    ("disk", "Disk", "hard-drive"),
    ("network", "Network", "network"),
)

USER_SECTIONS = (
    ("Overview", (
        ("", "Dashboard", "layout-dashboard"), ("system-health", "System Health", "heart-pulse"),
    )),
    ("Device Monitoring", (
        ("devices", "My Devices", "laptop"), ("connect-device", "Connect Device", "plug"),
        ("monitoring", "Real-Time Monitoring", "activity"), ("cpu", "CPU Analytics", "cpu"),
        ("memory", "Memory Analytics", "memory-stick"), ("gpu", "GPU Analytics", "monitor"),
        ("disk", "Disk Analytics", "hard-drive"), ("network", "Network Analytics", "network"),
        ("processes", "Running Processes", "list"),
    )),
    ("Data Management", (
        ("collection", "Data Collection", "radio"), ("dataset", "Personal Dataset", "database"),
    )),
    ("Artificial Intelligence", (
        ("predictions", "Failure Predictions", "chart-no-axes-combined"),
        ("models", "Personal Model Registry", "boxes"),
        ("pipeline", "Live Intelligence Pipeline", "activity"), ("investigations", "AI Agent Investigation", "sparkles"),
    )),
    ("Operations", (
        ("recommendations", "Recommended Actions", "list-checks"), ("actions", "Action History", "history"),
        ("incidents", "Incident History", "flag"), ("reports", "Performance Reports", "chart-column"),
    )),
)

SECTION_NOTES = {
    "system-health": "Health summaries will appear after a collector sends device metrics.",
    "collection": "Collection sessions will appear when an authenticated collector is available.",
    "dataset": "Your personal dataset will list samples after collection and validation are configured.",
    "predictions": "Prediction confidence requires a trained, evaluated model and an eligible sample.",
    "investigations": "An investigation will include source evidence after the agent workflow is connected.",
    "approvals": "Approval requests will arrive when authorized workflows can propose actions.",
}
