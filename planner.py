"""Локальная модель выбора действия и опциональный адаптер Ollama."""
import os
import httpx
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

EXAMPLES = {
    "status": ["статус сейчас в учете", "проверь оборудование", "указан код"],
    "history": ["что уже было история по журналу", "инцидент неисправность", "жалобы смены шум"],
    "card": ["карточка данные паспорт", "сверить статус на ТО", "расхождение с документами"],
    "rules": ["по регламенту срок устранения", "критичная неисправность насоса", "найди норматив"],
    "ticket": ["заведи заявку", "оформи осмотр", "требуется диагностика"],
    "finish": ["завершить сменный лист", "достаточно фактов", "противоречие отказ"],
}
vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))
samples = [(s, k) for k, texts in EXAMPLES.items() for s in texts]
model = LogisticRegression(alpha=1/15, solver="newton-cg").fit(vec.fit_transform([s for s, k in samples]), [k for s, k in samples])


def choose(task, facts, allowed):
    name = os.getenv("OLLAMA_MODEL")
    if name:
        prompt = (f"Ты диспетчер. Выбери ровно одно следующее действие из {allowed}. "
                  "status — учёт, history — журнал, rules — регламент, card — карточка, "
                  "ticket — предложить осмотр, finish — завершить. Ответь только именем. "
                  f"Задача: {task}. Полученные данные: {facts}")
        r = httpx.post("http://127.0.0.1:11434/api/generate", timeout=90,
                       json=dict(model=name, prompt=prompt, stream=False, options={"temperature": 0}))
        r.raise_for_status()
        data = r.json()
        action = data["response"].strip()
        if action not in allowed:
            raise ValueError("Недопустимый шаг модели")
        return action, {"model": name, "tokens": data.get("eval_count")}
    context = task + " " + " ".join(str(x) for x in facts.values())
    probabilities = model.predict_proba(vec.transform([context]))[0]
    scores = {str(k): round(float(v), 5) for k, v in zip(model.classes_, probabilities) if k in allowed}
    return max(scores, key=scores.get), {"model": "TF-IDF + LogisticRegression", "scores": scores}
