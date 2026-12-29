let nextId = 1;

function addTodo(list, text) {
  return [...list, { id: nextId++, text, done: false }];
}

function toggleTodo(list, id) {
  return list.map((t) => (t.id === id ? { ...t, done: !t.done } : t));
}

function removeTodo(list, id) {
  return list.filter((t) => t.id !== id);
}

module.exports = { addTodo, toggleTodo, removeTodo };
