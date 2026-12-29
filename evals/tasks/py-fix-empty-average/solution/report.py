TEAMS = {"red": [4, 8, 6], "blue": [], "green": [10]}


def average(scores):
    if not scores:
        return 0.0
    return sum(scores) / len(scores)


def main():
    for team, scores in TEAMS.items():
        print(f"{team}: {average(scores):.1f}")


if __name__ == "__main__":
    main()
