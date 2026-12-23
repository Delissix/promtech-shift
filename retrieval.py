import json
import re
from pathlib import Path
from sklearn.feature_extraction.text import TfidfVectorizer


class Index:
    def __init__(self):
        self.rows = []
        for path in sorted((Path(__file__).parent / "data/corpus").glob("*.json")):
            doc = json.loads(path.read_text(encoding="utf8"))
            for i, record in enumerate(doc["records"]):
                self.rows.append(dict(source=doc["doc_id"], record=i, ids=doc["equipment"],
                                      title=doc["title"], text=record["text"]))
        self.model = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))
        self.matrix = self.model.fit_transform(r["title"] + " " + r["text"] for r in self.rows)

    def search(self, kind, query, code):
        prefix = {"card": "CARD-", "history": "INC-", "rules": "REGL-"}[kind]
        if kind == "rules" and re.search("критич|срок", query.lower()):
            query += " срок устранения критичных неисправностей"
        scores = (self.matrix @ self.model.transform([query]).T).toarray().ravel()
        for i in scores.argsort()[::-1]:
            row = self.rows[i]
            if not row["source"].startswith(prefix):
                continue
            if kind != "rules" and code not in row["ids"]:
                continue
            if kind == "rules":
                if "насос" in row["title"].lower() and "насос" not in query.lower():
                    continue
                if scores[i] < .12 or ("срок" in query.lower() and "срок" not in row["text"].lower()):
                    continue
            return {**row, "score": round(float(scores[i]), 4)}
        return {"missing": "Подходящий фрагмент не найден"}
