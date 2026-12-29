const fs = require("fs");

const text = fs.readFileSync(process.argv[2], "utf8").toLowerCase();
const counts = new Map();
for (const w of text.match(/[a-z]+/g) || []) counts.set(w, (counts.get(w) || 0) + 1);
const top = [...counts].sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1)).slice(0, 3);
for (const [w, n] of top) console.log(`${w} ${n}`);
