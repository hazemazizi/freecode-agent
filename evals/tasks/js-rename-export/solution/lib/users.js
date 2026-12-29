const USERS = { 1: "Ana", 2: "Bo" };

function findUser(id) {
  return USERS[id] || null;
}

module.exports = { findUser };
