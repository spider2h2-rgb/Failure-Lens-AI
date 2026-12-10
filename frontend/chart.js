import { BarChart, LineChart } from "echarts/charts";
import { GridComponent, TooltipComponent, AriaComponent, DataZoomComponent } from "echarts/components";
import { init, use } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";

use([BarChart, LineChart, GridComponent, TooltipComponent, AriaComponent, DataZoomComponent, CanvasRenderer]);

export function renderDataChart(element, data) {
  const chart = init(element, null, { renderer: "canvas" });
  const time = data.kind === "time";
  const compact = element.dataset.chartCompact === "true";
  const values = time ? data.points : data.counts;
  const nonNullCount = time ? values.filter(value => value[1] !== null).length : values.filter(value => value > 0).length;
  if (!nonNullCount || (compact && time && nonNullCount < 2)) {
    chart.dispose();
    element.textContent = compact ? "Current reading only." : "No measurements in this time range.";
    element.classList.add("empty");
    return;
  }
  const update = () => {
    const style = getComputedStyle(element);
    const color = name => style.getPropertyValue(name).trim();
    const axisLabel = compact
      ? {color: color("--muted"), hideOverlap: true, fontSize: 10}
      : {color: color("--muted"), hideOverlap: true};
    chart.setOption({
      animation: false, aria: {enabled: true},
      grid: compact
        ? {left: 34, right: 8, top: 8, bottom: 20, containLabel: true}
        : {left: 65, right: 20, top: 22, bottom: 50, containLabel: true},
      tooltip: {trigger: "axis", renderMode: "richText"},
      xAxis: time ? {type: data.axis, axisLabel, splitLine: {show: false}} : {type: "category", data: data.labels, axisLabel},
      yAxis: {
        type: "value",
        axisLabel,
        name: compact ? "" : (data.unit || ""),
        nameTextStyle: {color: color("--muted")},
        splitLine: {lineStyle: {color: color("--border")}},
      },
      dataZoom: time && !compact ? [{type: "inside", zoomOnMouseWheel: "ctrl"}, {type: "slider", bottom: 8, height: 18}] : [],
      series: [{
        type: time ? "line" : "bar",
        name: data.name,
        data: values,
        showSymbol: false,
        connectNulls: compact,
        lineStyle: compact ? {width: 2, color: color("--accent")} : undefined,
        itemStyle: {color: color("--accent")},
      }],
    });
  };
  new ResizeObserver(() => chart.resize()).observe(element);
  new MutationObserver(update).observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});
  update();
}


export function renderCounts(element) {
  const chart = init(element, null, { renderer: "canvas" });
  const data = element.dataset;
  const values = [data.accounts, data.active, data.devices, data.messages].map(Number);
  const update = () => {
    const style = getComputedStyle(element);
    const color = name => style.getPropertyValue(name).trim();
    chart.setOption({
      animation: !matchMedia("(prefers-reduced-motion: reduce)").matches,
      aria: { enabled: true },
      grid: { left: 35, right: 12, top: 18, bottom: 42 },
      tooltip: { trigger: "axis" },
      xAxis: { type: "category", data: ["Accounts", "Active", "Devices", "Messages"], axisLabel: { color: color("--muted"), interval: 0 } },
      yAxis: { type: "value", minInterval: 1, min: 0, axisLabel: { color: color("--muted") }, splitLine: { lineStyle: { color: color("--border") } } },
      series: [{ type: "bar", data: values, itemStyle: { color: color("--accent"), borderRadius: [5, 5, 0, 0] }, barMaxWidth: 42 }],
    });
  };
  new ResizeObserver(() => chart.resize()).observe(element);
  new MutationObserver(update).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  update();
}
