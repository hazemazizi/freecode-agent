const USERS = { 1: "Ana", 2: "Bo" };

function getUser(id) {
  return USERS[id] || null;
}

module.exports = { getUser };
