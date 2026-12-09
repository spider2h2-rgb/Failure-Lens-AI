from django.urls import path

from actions import views as actions
from ai_agent import views as agent
from decision_engine import cohorts, views as prediction
from incidents import views as incidents
from ml_engine import views as models
from devices import views as devices
from datasets import views as datasets
from monitoring import capture_views, views as monitoring
from monitoring.history import GROUPS
from notifications import views as notifications
from visualization import views as visualization

from . import views

app_name = "dashboard"
urlpatterns = [
    path("", views.home, name="home"),
    path("activity/", visualization.activity, name="activity"),
    path("admin/", views.admin_home, name="admin"),
    path("admin/users/", views.users, name="users"),
    path("admin/users/<int:user_id>/access/", views.account_access, name="account_access"),
    path("admin/contact-messages/", views.contact_messages, name="contacts"),
    path("admin/audit/", views.audit, name="audit"),
    path("admin/pipeline/", visualization.admin_activity, name="admin_pipeline"),
    path("admin/datasets/", datasets.public_index, name="public_datasets"),
    path("admin/raw-data/", datasets.public_index),
    path("admin/data-quality/", datasets.public_index),
    path("admin/preprocessing/", datasets.public_index),
    path("admin/feature-engineering/", datasets.public_index),
    path("admin/ml-training/", models.admin_train, name="admin_ml"),
    path("admin/dl-training/", models.admin_train, {"deep": True}, name="admin_dl"),
    path("admin/models/", models.admin_registry, name="admin_models"),
    path("admin/model-comparison/", models.admin_registry, {"comparison": True}, name="admin_comparison"),
    path("admin/performance/", views.admin_performance, name="admin_performance"),
    path("admin/decision-engine/", views.admin_decision_engine, name="admin_decision_engine"),
    path("admin/logs/", views.admin_system_logs, name="admin_logs"),
    path("admin/ai-agents/", agent.admin_agent, name="admin_agent"),
    path("admin/incidents/", incidents.aggregate, name="admin_incidents"),
    path("admin/approvals/", actions.aggregate, name="admin_approvals"),
    path("admin/<slug:section>/", views.admin_section, name="admin_section"),
    path("intelligence/training/<uuid:pk>/", models.job_detail, name="training_job"),
    path("intelligence/training/<uuid:pk>/status/", models.job_status, name="training_status"),
    path("intelligence/models/<uuid:pk>/", models.model_detail, name="model_detail"),
    path("intelligence/models/<uuid:pk>/approve/", models.approve_model, name="model_approve"),
    path("intelligence/replay/", models.replay, name="model_replay"),
    path("data/import/", datasets.upload, name="dataset_import"),
    path("data/<uuid:pk>/", datasets.detail, name="dataset_detail"),
    path("data/<uuid:pk>/import/", datasets.upload, name="dataset_add_version"),
    path("data/<uuid:pk>/delete/", datasets.delete, name="dataset_delete"),
    path("data/<uuid:pk>/v/<int:version>/", datasets.detail, name="dataset_version"),
    path("data/<uuid:pk>/v/<int:version>/process/", datasets.process, name="dataset_process"),
    path("data/<uuid:pk>/v/<int:version>/trace/", datasets.trace_record, name="dataset_trace"),
    path("data/<uuid:pk>/v/<int:version>/export/<slug:format_name>/", datasets.download, name="dataset_export"),
    path("user/", views.user_home, name="user"),
    path("user/system-health/", views.user_system_health, name="user_system_health"),
    path("user/devices/", devices.list_devices, name="devices"),
    path("user/devices/collector/", devices.download_collector, name="collector_download"),
    path("user/devices/<uuid:pk>/", devices.detail, name="device"),
    path("user/devices/<uuid:pk>/manage/<slug:action>/", devices.manage, name="device_manage"),
    path("user/devices/<uuid:pk>/export/", monitoring.export_telemetry, name="telemetry_export"),
    path("user/connect-device/", devices.connect, name="connect_device"),
    path("user/notifications/", notifications.index, name="user_notifications"),
    path("user/pipeline/", visualization.user_activity, name="user_pipeline"),
    path("user/dataset/", datasets.personal_index, name="personal_datasets"),
    path("user/collection/", capture_views.index, name="collection"),
    path("user/collection/<int:pk>/", capture_views.detail, name="capture"),
    path("user/collection/<int:pk>/export/", capture_views.export, name="capture_export"),
    path("user/collection/<int:pk>/<slug:action>/", capture_views.control, name="capture_control"),
    path("user/monitoring/", monitoring.analytics, {"section": "monitoring"}, name="monitoring"),
    *[path(f"user/{section}/", monitoring.analytics, {"section": section}) for section in GROUPS if section != "monitoring"],
    path("user/predictions/", prediction.predictions, name="intelligence_predictions"),
    path("user/predictions/<int:pk>/review/", prediction.review_outcome, name="prediction_outcome"),
    path("user/models/", models.personal_registry, {"comparison": True}, name="personal_models"),
    path("user/models/prepare/", cohorts.build, name="prepare_recordings"),
    path("user/ml-training/", models.personal_train, name="personal_ml"),
    path("user/dl-training/", models.personal_train, {"deep": True}, name="personal_dl"),
    path("user/intelligence/<uuid:pk>/", prediction.device_settings, name="intelligence_device"),
    path("user/intelligence/<uuid:pk>/configure/", prediction.configure, name="intelligence_configure"),
    path("user/intelligence/<uuid:pk>/model/<slug:layer>/", prediction.deployment, name="model_deploy"),
    path("user/intelligence/<uuid:pk>/baseline/", prediction.baseline, name="device_baseline"),
    path("user/investigations/", agent.preferences, name="agent_preferences"),
    path("user/incidents/", incidents.index, name="intelligence_incidents"),
    path("user/incidents/<uuid:pk>/", incidents.detail, name="intelligence_incident"),
    path("user/incidents/<uuid:pk>/review/", incidents.review, name="incident_review"),
    path("user/approvals/", actions.index, name="action_approvals"),
    path("user/approvals/create/", actions.create, name="action_create"),
    path("user/approvals/<uuid:pk>/review/", actions.review, name="action_review"),
    path("user/recommendations/", actions.index, {"mode": "pending"}, name="user_recommendations"),
    path("user/actions/", actions.index, {"mode": "history"}, name="user_actions"),
    path("user/reports/", views.user_performance_reports, name="user_reports"),
    path("user/<slug:section>/", views.user_section, name="user_section"),
]
