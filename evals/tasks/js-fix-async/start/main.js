const { fetchRows } = require("./db");

async function load() {
  const rows = fetchRows();
  return rows.length;
}

load().then((n) => console.log(`loaded ${n} rows`));
