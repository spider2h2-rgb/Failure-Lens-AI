import { readFile, writeFile } from "node:fs/promises";

const dependencies = [
  ["Tailwind CSS", "tailwindcss", "LICENSE"],
  ["Lucide Static", "lucide", "LICENSE"],
  ["Three.js", "three", "LICENSE"],
  ["Apache ECharts", "echarts", "LICENSE", "NOTICE"],
  ["zrender", "zrender", "LICENSE"],
  ["tslib", "tslib", "LICENSE.txt", "CopyrightNotice.txt"],
  ["GSAP", "gsap"],
];
const notices = ["Third-party notices for FailureLens AI browser assets"];
for (const [name, folder, ...documents] of dependencies) {
  const path = "node_modules/" + folder + "/";
  const manifest = JSON.parse(await readFile(path + "package.json", "utf8"));
  const header = name + " " + manifest.version + "\n" + manifest.license;
  const texts = await Promise.all(documents.map(file => readFile(path + file, "utf8")));
  notices.push([header, ...texts].join("\n\n"));
}
await writeFile("static/bundles/THIRD_PARTY_NOTICES.txt", notices.join("\n\n" + "=".repeat(75) + "\n\n") + "\n", "utf8");
