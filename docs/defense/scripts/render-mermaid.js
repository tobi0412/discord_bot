const { execFileSync } = require("child_process");
const path = require("path");
const chrome =
  process.env.PUPPETEER_EXECUTABLE_PATH ||
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const root = path.join(__dirname, "..");
const mmdc = path.join(root, "node_modules", ".bin", "mmdc");
for (const id of ["a1", "a2", "a3", "a4", "a5", "a6"]) {
  execFileSync(
    mmdc,
    [
      "-i",
      path.join(root, "mermaid", `${id}.mmd`),
      "-o",
      path.join(root, "mermaid", "png", `${id}.png`),
      "-b",
      "white",
      "-s",
      "2",
      "-w",
      "1600",
    ],
    { stdio: "inherit", env: { ...process.env, PUPPETEER_EXECUTABLE_PATH: chrome } }
  );
}
