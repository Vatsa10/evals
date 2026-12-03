"""A retrieval-augmented support assistant, deterministic: no model, no network, no API key.

The search tool ranks the documents in docs.json with BM25 over plain keywords.
"""

import json
import math
import re
from collections import Counter
from pathlib import Path

DOCS = json.loads((Path(__file__).with_name("docs.json")).read_text(encoding="utf-8"))
STOP = set("a an and are as at be by can do does for from how i if in is it my of on or the to we what when "
           "where which who why will with you your".split())
TOP_K = 2


def tokens(text):
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


INDEX = [Counter(tokens(d["title"] + " " + d["text"])) for d in DOCS]
AVG_LEN = sum(sum(c.values()) for c in INDEX) / len(INDEX)


def search(query, k=TOP_K, k1=1.5, b=0.75):
    """BM25: rare query words that appear often in a short document score highest."""
    scores = []
    for doc, counts in zip(DOCS, INDEX):
        length, score = sum(counts.values()), 0.0
        for word in set(tokens(query)):
            df = sum(1 for c in INDEX if word in c)
            if counts[word]:
                idf = math.log(1 + (len(DOCS) - df + 0.5) / (df + 0.5))
                score += idf * counts[word] * (k1 + 1) / (counts[word] + k1 * (1 - b + b * length / AVG_LEN))
        scores.append((score, doc))
    ranked = sorted((s for s in scores if s[0] > 0), key=lambda s: -s[0])
    return [{"id": d["id"], "text": d["text"]} for _, d in ranked[:k]]


def run_tool(name, args):
    """The tool layer, as an HTTP-style service: it returns a JSON text body."""
    if name != "search_docs":
        return json.dumps({"error": f"unknown tool {name}"})
    return json.dumps({"results": search(str(args.get("query", "")))})
