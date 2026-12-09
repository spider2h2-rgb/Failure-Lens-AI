from time import perf_counter
from typing import TypedDict

from django.core.serializers.json import DjangoJSONEncoder
import json

from monitoring.events import emit

from .providers import summarize
from .tools import EvidenceTools

MAX_TOOLS = 10
BUDGET_SECONDS = 4
DOMAIN_TOOLS = {
    "memory": ("get_memory_history", "get_memory_metrics", "get_top_memory_processes", "get_gpu_metrics"),
    "cpu": ("get_cpu_history", "get_top_cpu_processes", "get_temperature_history"),
    "disk": ("get_disk_metrics", "get_historical_metrics", "get_system_logs"),
    "network": ("get_network_metrics", "get_historical_metrics", "get_system_logs"),
    "gpu": ("get_gpu_metrics", "get_temperature_history", "get_top_memory_processes"),
}


class State(TypedDict, total=False):
    plan: list
    objective: str
    tools: list
    findings: dict
    report: dict


def investigation_report(investigation, *, allow_provider=False):
    context = EvidenceTools(investigation)
    registry = context.registry()
    owner_id, device_id = context.owner.pk, context.device.pk
    def event(stage, **kwargs):
        emit(owner_id, "Investigation agent", "Evidence registry", stage, device_id=device_id,
             correlation_id=investigation.pk, **kwargs)

    def plan(_):
        prediction = context.prediction
        text = " ".join((
            investigation.incident.condition.lower(),
            " ".join(item["metric"] for item in prediction.anomaly.get("affected_metrics", [])) if prediction else "",
        ))
        chosen = ["get_device_health"]
        for topic, tools in DOMAIN_TOOLS.items():
            if topic in text or (topic == "memory" and ("ram" in text or "swap" in text)):
                chosen.extend(tools)
        chosen.extend(("get_historical_metrics", "get_application_logs", "analyze_metric_correlations",
                       "get_previous_incidents", "verify_system_recovery"))
        return {"plan": list(dict.fromkeys(chosen))[:MAX_TOOLS],
                "objective": "Determine which observed measurements support the incident and what evidence is missing."}

    def collect(state):
        findings, activity = {}, []
        started = perf_counter()
        for name in state["plan"]:
            if perf_counter() - started > BUDGET_SECONDS:
                break
            started_tool = perf_counter()
            event("agent.tool_called", tool=name)
            result = registry[name]()
            result = json.loads(json.dumps(result, cls=DjangoJSONEncoder, allow_nan=False))
            status = "observed" if result and result.get("metrics", True) else "unavailable"
            activity.append({"tool": name, "status": status, "duration_ms": round((perf_counter() - started_tool) * 1000, 2)})
            findings[name] = result
            event("agent.tool_result", status=status, tool=name, tool_status=status,
                  duration_ms=(perf_counter() - started_tool) * 1000)
        return {"tools": activity, "findings": findings}

    def explain(state):
        findings = state["findings"]
        memory = findings.get("get_memory_history", {}).get("metrics", {})
        available = memory.get("ram_available_bytes", {})
        swap = memory.get("swap_used_bytes", {})
        latest_memory = findings.get("get_memory_metrics", {}).get("metrics", {})
        pressure = (
            bool(available) and bool(swap) and available["latest"] < available["first"]
            and swap["latest"] > swap["first"] and latest_memory.get("ram_pct", 0) >= 90
        )
        cpu_hist = findings.get("get_cpu_history", {}).get("metrics", {}).get("cpu_pct", {})
        cpu_saturated = (
            bool(cpu_hist) and cpu_hist.get("latest", 0) >= 90 and cpu_hist.get("mean", 0) >= 80
            and bool(findings.get("get_top_cpu_processes", {}).get("processes") or findings.get("get_temperature_history", {}).get("metrics"))
        )
        disk_latest = findings.get("get_disk_metrics", {}).get("metrics", {})
        disk_hist = findings.get("get_historical_metrics", {}).get("metrics", {}).get("disk_busy_pct", {})
        disk_bottleneck = disk_latest.get("disk_busy_pct", 0) >= 90 or disk_hist.get("latest", 0) >= 90
        hist_metrics = findings.get("get_historical_metrics", {}).get("metrics", {})
        net_in = hist_metrics.get("net_errors_in", {})
        net_out = hist_metrics.get("net_errors_out", {})
        network_degraded = (
            (bool(net_in) and net_in.get("latest", 0) > net_in.get("first", 0))
            or (bool(net_out) and net_out.get("latest", 0) > net_out.get("first", 0))
        )
        if pressure:
            conclusion = "Falling available memory and rising swap use support memory pressure. Process samples may help identify contributing workloads."
            cause, confidence = "memory_pressure", "Supported by corroborating measurements"
            recommendation = "Reduce optional workload or review the highest measured memory consumers, then compare follow-up telemetry."
        elif cpu_saturated:
            conclusion = "Sustained elevated CPU utilization and corroborating process or thermal evidence support CPU saturation."
            cause, confidence = "cpu", "Supported by corroborating measurements"
            recommendation = "Inspect the highest measured CPU processes and verify cooling or workload scheduling."
        elif disk_bottleneck:
            conclusion = "High measured disk busy percentage indicates a storage I/O bottleneck."
            cause, confidence = "disk", "Supported by corroborating measurements"
            recommendation = "Check storage-intensive processes and defer non-essential background disk tasks."
        elif network_degraded:
            conclusion = "Increasing measured network receive or transmit errors indicate network interface degradation."
            cause, confidence = "network", "Supported by corroborating measurements"
            recommendation = "Verify link stability and inspect interface error counters during follow-up telemetry."
        else:
            conclusion = "The available measurements do not establish a root cause."
            cause, confidence = "unknown", "Uncertain"
            recommendation = "Collect another workload interval and compare it against reviewed normal behavior."
        missing = [item["tool"] for item in state["tools"] if item["status"] != "observed"]
        latest = context.latest
        result = {
            "conclusion": conclusion, "cause": cause, "confidence": confidence, "recommendation": recommendation,
            "missing_evidence": missing, "activities": state["tools"], "evidence": findings,
            "observed_at": latest.observed_at.isoformat() if latest else None,
            "permission_scope": "Read-only, authenticated device telemetry",
        }
        if context.prediction is not None:
            result["prediction"] = {
                "state": context.prediction.state, "confidence": context.prediction.confidence,
                "calibrated_probability": context.prediction.probability,
                "horizon_seconds": context.prediction.horizon_seconds,
                "anomaly_score": context.prediction.anomaly.get("score"),
            }
        if allow_provider:
            text, mode = summarize({
                "cause_supported": cause, "corroborating_memory_trend": pressure,
                "tools_used": len(state["tools"]), "unavailable_tools": len(missing),
            })
            result["provider"], result["optional_summary"] = mode, text
        return {"report": result}

    try:
        from langgraph.graph import END, START, StateGraph
        from langsmith import tracing_context
    except ModuleNotFoundError:
        state = plan({})
        state.update(collect(state))
        state.update(explain(state))
    else:
        graph = StateGraph(State)
        graph.add_node("plan", plan)
        graph.add_node("collect", collect)
        graph.add_node("explain", explain)
        graph.add_edge(START, "plan")
        graph.add_edge("plan", "collect")
        graph.add_edge("collect", "explain")
        graph.add_edge("explain", END)
        with tracing_context(enabled=False):
            state = graph.compile().invoke({}, config={"recursion_limit": 7})
    return state["objective"], state["report"]
