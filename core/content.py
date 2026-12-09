PUBLIC_PAGES = (
    ("home", "Home"), ("about", "About Us"), ("features", "Features"),
    ("how", "How It Works"), ("architecture", "Architecture"),
    ("documentation", "Documentation"), ("contact", "Contact Us"),
)

COMPONENTS = (
    ("laptop", "Laptop", "The monitored device is the source of system samples.", "laptop"),
    ("collector", "Collector", "The installed collector sends measured system metrics under a registered device identity.", "radio"),
    ("network", "Network", "An authenticated transport carries samples into the platform.", "network"),
    ("server", "Server", "Django validates device enrollment and accepts authenticated telemetry.", "server"),
    ("database", "Database", "SQLite stores workspace records and telemetry locally. PostgreSQL can be configured.", "database"),
    ("ml", "ML model", "XGBoost, Random Forest, and threshold baselines score trailing windows with TreeSHAP explanations.", "chart-no-axes-combined"),
    ("neural", "Neural network", "PyTorch LSTM Autoencoder evaluates temporal reconstruction error when escalated.", "brain-circuit"),
    ("agent", "AI agent", "LangGraph investigation workflow gathers evidence via 18 allowlisted tools for owner review.", "sparkles"),
)

FEATURES = (
    ("shield-check", "Account boundaries", "Dedicated admin and user workspaces enforce role and ownership checks.", "Available"),
    ("laptop", "Device monitoring", "Enroll a device and use the installed collector to see available CPU, memory, disk, GPU and network measurements.", "Available"),
    ("chart-no-axes-combined", "Machine learning", "Train and evaluate classifiers with independently labelled recordings before approving a compatible device deployment.", "Available"),
    ("brain-circuit", "Deep learning", "Train an LSTM autoencoder on reviewed normal recordings and inspect reconstruction evidence.", "Available"),
    ("sparkles", "Agentic investigation", "Review a bounded investigation's evidence and approve any proposed corrective action separately.", "Available"),
    ("network", "Live 3D visualization", "Inspect real backend execution events, packet payloads, SHAP charts, and LSTM reconstructions in 3D or 2D.", "Available"),
)

FAQ = (
    ("Does the public architecture explorer show live device data?", "The homepage explorer illustrates the platform components. Live device readings and real backend execution events appear in the signed-in Live Intelligence Pipeline."),
    ("Can an administrator read my device records?", "The admin interface uses aggregate platform counts. Individual registrations, telemetry, and device views belong to their owners."),
    ("Do I need an API key or cloud account?", "No paid API key is required. The local project runs with SQLite, bundled browser assets, deterministic evidence reports, and optional local Ollama."),
    ("When do predictions and investigations appear?", "Deploy an evaluated, approved model to an enrolled device and collect fresh telemetry. Critical states and investigations activate automatically according to your settings."),
)

PAGES = {
    "about": {
        "title": "About FailureLens AI",
        "intro": "An adaptive system intelligence and agentic investigation platform.",
        "sections": (
            ("Problem statement", "A CPU spike, a saturated disk and a pair of failed jobs often arrive as separate signals. Investigating how those signals fit together takes time."),
            ("Adaptive solution", "FailureLens AI connects device context, causal preprocessing, Level 1 ML classifiers, Level 2 LSTM Autoencoders, Level 3 LangGraph evidence investigation, and live 3D execution tracking."),
            ("Security and privacy", "Device registration views and telemetry are scoped to the authenticated owner. Administrators manage platform access, public research datasets, and aggregate statistics."),
        ),
    },
    "features": {"title": "Platform features", "intro": "Explore the adaptive ML, DL, agentic investigation, and live visualization workspace capabilities."},
    "how": {
        "title": "How it works", "intro": "Follow the path from a registered device to a reviewed action.",
        "sections": (
            ("Register a device", "A signed-in device owner creates a registration and runs the lightweight collector with an enrollment credential."),
            ("Collect and prepare signals", "The collector sends observed samples for validation and storage. You can save workload sessions and run causal preprocessing."),
            ("Predict and investigate", "Approved ML and LSTM models score incoming telemetry windows, and the AI Agent gathers evidence across 18 read-only tools when escalated."),
            ("Review, act, and visualize", "Authorized owners approve or reject proposed actions with before/after verification, while watching real backend events flow through the 3D/2D pipeline."),
        ),
    },
    "architecture": {"title": "Platform architecture", "intro": "Inspect each component and follow the adaptive intelligence route between them."},
    "documentation": {
        "title": "Documentation", "intro": "Get started with the local FailureLens AI workspace.",
        "sections": (
            ("Workspace access", "Register a User account or sign in with an account supplied by your administrator. The dashboard opens according to your role."),
            ("Device registrations", "Open My Devices to register a device. Use the device identifier and one-time enrollment credential to start the downloaded collector."),
            ("Live intelligence pipeline", "Open Live Intelligence Pipeline to watch real WebSocket-streamed backend events in 3D or 2D, inspect packets, and replay recorded traces."),
            ("Local project", "The project README and docs/ directory cover Windows setup, worker lanes, Phase 3 training, Phase 4 visualization, and automated tests."),
        ),
    },
    "privacy": {
        "title": "Privacy policy", "intro": "Data handled by the FailureLens AI workspace.",
        "sections": (
            ("What the workspace stores", "The application stores account details, hashed passwords, profile settings, device registration metadata, measured telemetry, user-supplied datasets, notifications and audit records. Contact messages are stored for authorized review."),
            ("Who can access records", "Users can access their own profile, devices and notifications. Administrators can manage accounts, review contact submissions and see account security events."),
            ("Contact", "Use the contact page or the listed contact address to ask the operator about access, correction or removal."),
        ),
    },
    "terms": {
        "title": "Terms of use", "intro": "Ground rules for using the FailureLens AI workspace.",
        "sections": (
            ("Accounts", "Provide account information you are authorized to use and keep your credentials secure."),
            ("Device access", "Register only devices you own or are authorized to manage. The architecture explorer illustrates proposed capabilities."),
            ("Acceptable use", "Respect other users and the application operator. Report access or data concerns using the contact page."),
        ),
    },
}
