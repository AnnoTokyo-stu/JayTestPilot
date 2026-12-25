const http = require("node:http");
const { promisify } = require("node:util");
const run = promisify(require("node:child_process").execFile);
const fs = require("node:fs");
const path = require("node:path");
const out = path.resolve(process.argv[2]);
const server = http.createServer((req, res) => {
  const sku = req.url.split("/").pop();
  const auth = req.headers.authorization;
  const valid = ["alpha", "beta"].includes(sku) && (!auth || auth === "Bearer " + sku);
  res.writeHead(valid ? 200 : 400, {"Content-Type": "application/json"});
  res.end(JSON.stringify({sku}));
});
server.listen(18975, "127.0.0.1", async () => {
  try {
    for (const name of ["pass", "fail"]) {
      const report = path.join(out, name + ".json");
      const jtl = path.join(out, name + ".jtl");
      const options = {cwd: __dirname, timeout: 60000};
      let status = 0;
      try {
        await run(process.execPath, [process.env.NEWMAN_JS, "run", name + ".postman_collection.json",
          "-e", "environment.json", "-d", "items.csv", "-r", "json", "--reporter-json-export", report], options);
      } catch (error) {
        if (error.code !== 1 || name !== "fail") throw error;
        status = error.code;
      }
      const result = JSON.parse(fs.readFileSync(report)).run;
      const {stdout} = await run(process.env.JAVA_BIN, ["-jar", process.env.JMETER_JAR,
        "-n", "-t", name + ".jmx", "-l", jtl, "-j", jtl + ".log"], options);
      console.log(stdout);
      const rows = fs.readFileSync(jtl, "utf8").trim().split(/\r?\n(?=\d{13},)/).slice(1);
      const failed = name === "fail" ? 2 : 0;
      console.log(name, status, result.stats.assertions, rows);
      if (result.executions.length !== 4 || result.stats.assertions.total !== 6 ||
          result.failures.length !== failed || result.failures.some(f => f.error.test !== "status") ||
          rows.length !== 2 || rows.filter(row => row.includes(",false,")).length !== failed ||
          !rows.every((row, i) => row.includes(",200,") && row.includes("/items/" + ["alpha","beta"][i]))) {
        throw Error("Reference mismatch");
      }
    }
  } finally {
    server.close();
  }
});
