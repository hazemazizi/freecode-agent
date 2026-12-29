function total(prices) {
  let sum = 0;
  for (const p of prices) {
    sum += Number(p);
  }
  return sum;
}

module.exports = { total };

if (require.main === module) {
  console.log("total: " + total(["10", "2.5", "2.55"]).toFixed(2));
}
