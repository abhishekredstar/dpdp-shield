"""Score the detectors on tests/messages.txt.  Run: python -m tests.evaluate

A hit needs the right type and the exact span. Anything else is a miss (false
negative) or a false alarm (false positive). "Masked" also counts values that
were fully hidden under a different label.
"""
import re
from pathlib import Path

from shield.pii import TYPES, detect

LABEL = re.compile(r"\{\{([A-Z_]+):(.+?)\}\}")


def load():
    for line in Path(__file__).with_name("messages.txt").read_text("utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        line = line.replace("HARD ", "", 1) if line.startswith("HARD ") else line
        text, spans, pos = "", set(), 0
        for m in LABEL.finditer(line):
            text += line[pos:m.start()]
            spans.add((len(text), len(text) + len(m[2]), m[1]))
            text += m[2]
            pos = m.end()
        yield text + line[pos:], spans


def evaluate():
    score = {t: dict(tp=0, fp=0, fn=0) for t in TYPES}
    hidden = total = messages = 0
    errors = []
    for text, expected in load():
        messages += 1
        got = {(f.start, f.end, f.type) for f in detect(text)}
        for s, e, t in expected & got:
            score[t]["tp"] += 1
        for s, e, t in sorted(expected - got):
            score[t]["fn"] += 1
            errors.append(f"MISS  {t:<13}{text[s:e]!r}  in: {text}")
        for s, e, t in sorted(got - expected):
            score[t]["fp"] += 1
            errors.append(f"FALSE {t:<13}{text[s:e]!r}  in: {text}")
        total += len(expected)
        hidden += sum(any(gs <= s and e <= ge for gs, ge, _ in got) for s, e, _ in expected)
    return score, errors, hidden, total, messages


def main():
    score, errors, hidden, total, messages = evaluate()
    score["OVERALL"] = {k: sum(v[k] for v in score.values()) for k in ("tp", "fp", "fn")}
    print("| Type | Labelled | Caught | Missed | False alarms | Recall | Precision |")
    print("|---|---|---|---|---|---|---|")
    for t, c in score.items():
        recall = c["tp"] / max(1, c["tp"] + c["fn"])
        precision = c["tp"] / max(1, c["tp"] + c["fp"])
        print(f"| {t} | {c['tp'] + c['fn']} | {c['tp']} | {c['fn']} | {c['fp']} | {recall:.1%} | {precision:.1%} |")
    print(f"\n{messages} messages. Fully masked under any label: {hidden}/{total}\n")
    print("\n".join(errors))


if __name__ == "__main__":
    main()
