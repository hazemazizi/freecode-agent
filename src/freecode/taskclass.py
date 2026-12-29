"""Classify what kind of task a prompt is (coding, writing documents, math, ...) without calling a model."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# (pattern, weight). Each distinct matched keyword counts once, per pattern at most 3 keywords.
PATTERNS: Dict[str, List[Tuple[str, float]]] = {
    "writing": [
        (r"\b(document(?:ation)?s?|docs?|readme|report|essay|article|blog|post|newsletter|letter|"
         r"cover letter|cv|resume|résumé|proposal|memo|story|poem|speech|press release|bio|biography|"
         r"paragraph|thesis|dissertation|chapter|(?:meeting|into|the) minutes|minutes of|announcement|tweet|linkedin|summary|abstract|"
         r"guide|tutorial|manual|user guide|white ?paper|caption|slogan|translation|translate|changelog|"
         r"release notes|docstrings?|marketing copy|copywriting|"
         r"rapport|lettre|mémoire|memoire|compte rendu|dissertation|résumer|resumer)\b", 3.0),
        (r"\b(write|draft|compose|rewrite|rephrase|proofread|polish|edit my|summari[sz]e|redact|"
         r"rédige|redige|rédiger|écris|ecris|écrire|traduis|corrige)\b", 1.5),
        (r"\b(?:an|this|the|my|a) e-?mails?\b(?! (?:column|field|address|is|was|already|validation))", 1.5),
        (r"\.(md|docx?|txt|rst|odt)\b", 2.0),
    ],
    "coding": [
        (r"\b(bug|bugs|error|errors|exception|traceback|stack ?trace|fix|refactor|implement|function|class|"
         r"method|variable|compile|compiler|build|unit tests?|tests?|api|endpoint|script|code|debug|crash|"
         r"install|dependency|dependencies|package|library|framework|module|import|typescript|javascript|"
         r"python|java|c\+\+|c#|rust|golang|php|ruby|kotlin|swift|sql|regex|docker|git|deploy|backend|"
         r"server|database|cli|algorithm|repo|repository|lint|typing|async|thread|pip|npm|venv|pytest|jest|"
         r"vitest|slow|performance)\b", 2.0),
        (r"\.(py|js|ts|tsx|jsx|java|cs|cpp|c|h|go|rs|php|rb|kt|swift|sql|sh|ps1|bat|json|yaml|yml|toml)\b", 2.0),
        (r"```|\b\w+\(\)|def |class |=>|\{\s*$", 2.0),
        (r"\b(game|app|application|program|tool|bot|automation|automate|feature)\b", 1.0),
        (r"\b(?:write|create|make|build) (?:a |an |the |some )?(?:\w+ ){0,2}(?:program|script|function|class|"
         r"command|bot|api|server|module|tests?|query|endpoint)\b|\b(?:endpoint|route|returns? \d{3})\b", 3.0),
    ],
    "webdev": [
        (r"\b(website|web ?site|web ?app|webapp|landing page|home ?page|html|css|scss|tailwind|bootstrap|"
         r"react|vue|svelte|angular|next\.?js|nuxt|vite|frontend|front-end|ui|ux|user interface|layout|"
         r"responsive|navbar|nav bar|animation|dashboard|portfolio|dark mode|web page|webpage|page design|"
         r"figma|mockup|component|stylesheet|font|colou?r scheme|theme|browser|canvas|chrome extension|"
         r"site web|site internet|page web|e-?mail template|html e-?mail)\b", 3.0),
        # UI words without "web" in them: "center this div", "the sidebar overlaps on mobile"
        (r"\b(div|sidebar|side bar|header|footer|hero|modal|popup|pop-up|tooltip|spinner|button|buttons|"
         r"hover|scroll|scrolling|carousel|slider|dropdown|menu|icons?|pricing table|"
         r"mobile|on (?:my )?phone|téléphone|smartphone|affiche|affichage|look(?:s)? (?:ugly|nicer|better|modern)|"
         r"flickers?|overlaps?|align(?:ed|ment)?|center|centre|spacing|padding|margin|look (?:prettier|uglier)|"
         r"(?:make|making) (?:it|the \w+(?: \w+)?) (?:prettier|nicer|cleaner)|top bar|navigateur|"
         r"search bar|small screens?|screen sizes?|stretched|in the browser|page d'accueil|moche)\b", 2.0),
    ],
    "math": [
        (r"\b(math|maths|equation|equations|solve|proof|prove|theorem|calculate|calculus|integral|derivative|"
         r"probability|statistics|algebra|geometry|matrix|matrices|optimi[sz]ation|combinatorics|"
         r"big-?o|complexity|logic puzzle|riddle|physics|formula|how many ways|eigen\w*|prime number|"
         r"permutations?|combinations?|équation|equation du|résous|resous)\b", 3.0),
        (r"\b\d+\s*%|\bpercent\b", 3.0),
        (r"\b\d+\s*(?:km/h|mph|km|miles|kg)(?!\w)|\b(?:distance|interest|percentage|irrational|"
         r"square root|histogram)\b", 2.0),
        (r"\d\s*[\+\-\*/\^=]\s*\d|\bx\s*[\+\-\*/\^=]", 1.0),
    ],
    "data": [
        (r"\b(csv|excel|xlsx|spreadsheets?|dataset|data ?set|data analysis|analy[sz]e (?:the |this |my )?data|"
         r"pandas|dataframe|chart|charts|plot|graph|visuali[sz]e|visuali[sz]ation|pivot|kpi|metrics|"
         r"sales data|survey results|jupyter|notebook|outliers?|ventes|graphique|tableur)\b", 3.0),
        (r"\b(average|mean|median|per (?:day|week|month|hour|user|category)|aggregate|group by|top \d+|"
         r"bank statement|budget|expenses|totals?|histogram|merge (?:the |two |these )*(?:spreadsheets|tables|files|csvs?)|"
         r"busiest|according to the \w+ (?:table|file|data))\b", 2.0),
    ],
    "general": [
        (r"^\s*(what|why|how|when|who|which|explain|describe|tell me|can you explain|is it|are there|"
         r"should i|difference between|compare|pros and cons|meaning of|qu'est|pourquoi|comment|explique|"
         r"c'est quoi)\b", 2.5),
        (r"\?\s*$", 1.0),
    ],
}

MIX_AT = 0.6  # the runner-up task counts when it scores at least this share of the winner's score

FOLLOW_UP = re.compile(
    r"^\s*(continue|go on|go ahead|keep going|next|yes|yep|yeah|ok|okay|sure|do it|proceed|try again|again|"
    r"retry|thanks|thank you|perfect|great|nice|good|done|oui|vas-y|continue stp|d'accord)\b[\s.!]*$", re.I)

_COMPILED = {task: [(re.compile(p, re.I | re.M), w) for p, w in pats] for task, pats in PATTERNS.items()}


@dataclass
class TaskGuess:
    task: str
    confidence: float                       # 0..1
    scores: Dict[str, float] = field(default_factory=dict)
    reason: str = ""
    mix: Dict[str, float] = field(default_factory=dict)  # mixed request: task -> weight (the two top tasks), else {}


def classify(text: str, has_images: bool = False, previous: Optional[str] = None) -> TaskGuess:
    """Guess the task type of a user prompt. Follow-ups ('continue', 'yes') keep the previous task."""
    raw = text or ""
    # only look at what the user typed, not at attached file contents
    typed = raw.split("\n\n<file path=")[0].split("\n\n<directory path=")[0]
    if has_images:
        return TaskGuess("vision", 1.0, {}, "an image is attached")
    if previous and FOLLOW_UP.match(typed.strip()):
        return TaskGuess(previous, 0.9, {}, "follow-up message")
    scores: Dict[str, float] = {}
    matched: Dict[str, List[str]] = {}
    for task, pats in _COMPILED.items():
        total = 0.0
        for rx, w in pats:
            found = {m.group(0).lower().strip() for m in rx.finditer(typed)}
            if found:
                total += w * min(3, len(found))
                matched.setdefault(task, []).extend(sorted(found)[:3])
        if total:
            scores[task] = total
    if not scores:
        task = previous or "coding"
        return TaskGuess(task, 0.3, scores, "no clear signal" + (" - kept previous task" if previous else ""))
    # small tie-breaking preferences: specific tasks win over generic ones
    order = ["webdev", "writing", "data", "math", "coding", "general"]
    best = max(scores, key=lambda t: (scores[t], -order.index(t)))
    ranked = sorted(scores.values(), reverse=True)
    margin = ranked[0] - (ranked[1] if len(ranked) > 1 else 0.0)
    confidence = max(0.35, min(1.0, 0.45 + margin / 8.0))
    reason = "matched: " + ", ".join(matched.get(best, [])[:4])
    # a mixed request ("write a README and fix the build"): the runner-up scores close to the winner, so models are
    # ranked on both tasks, weighted by score. "general" never mixes (it is the fallback for questions).
    mix: Dict[str, float] = {}
    others = sorted((t for t in scores if t != best), key=lambda t: -scores[t])
    if others and best != "general" and others[0] != "general" and scores[others[0]] >= MIX_AT * scores[best]:
        second = others[0]
        total = scores[best] + scores[second]
        mix = {best: round(scores[best] / total, 2), second: round(scores[second] / total, 2)}
        reason += f"; also {second}: " + ", ".join(matched.get(second, [])[:3])
    return TaskGuess(best, confidence, scores, reason, mix)
