function fetchRows() {
  return new Promise((resolve) => setTimeout(() => resolve([{ id: 1 }, { id: 2 }, { id: 3 }]), 20));
}

module.exports = { fetchRows };
