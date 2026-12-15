"""
review_sentiment.py - shows emotion + positive / neutral / negative on reviews
using YOUR trained ANN (sentiment) and NRCLex (emotion).

Needs these 2 files next to this file (created by train_sentiment_ann.ipynb):
    sentiment_model.keras
    count_vectorizer.pkl
Until they exist, no sentiment badges are shown (the website still works normally).
Emotion needs:  pip install NRCLex
"""
import os
import re
import pickle

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
NAMES = ["negative", "neutral", "positive"]      # same order as in the notebook

# ---- load the trained model once, when the app starts ----
model = None
cv = None
try:
    from tensorflow.keras.models import load_model
    model = load_model(os.path.join(BASE_DIR, "sentiment_model.keras"))
    with open(os.path.join(BASE_DIR, "count_vectorizer.pkl"), "rb") as f:
        cv = pickle.load(f)
    # the model and the vectorizer must come from the SAME training run
    if model.input_shape[-1] != len(cv.vocabulary_):
        print("[sentiment] MISMATCH: sentiment_model.keras expects "
              f"{model.input_shape[-1]} words but count_vectorizer.pkl has {len(cv.vocabulary_)}. "
              "Re-run ALL cells of train_sentiment_ann.ipynb so both files are saved together, "
              "then copy BOTH files next to app.py.")
        model = None
    else:
        print("[sentiment] model loaded")
except Exception as e:
    print("[sentiment] model not loaded - run train_sentiment_ann.ipynb and copy its 2 files here.", e)

# ---- emotion detection (NRCLex + a few review-specific fixes) ----
try:
    from nrclex import NRCLex
except Exception as e:
    NRCLex = None
    print("[emotion] NRCLex not available - run: pip install NRCLex", e)

# Order matters: when two emotions tie, the first one in the list wins.
POSITIVE_EMOTIONS = ["joy", "trust", "anticipation", "surprise"]
NEGATIVE_EMOTIONS = ["sadness", "anger", "fear", "disgust"]
ALL_EMOTIONS = POSITIVE_EMOTIONS + NEGATIVE_EMOTIONS

# Words that are normal book-talk, NOT the reviewer's feelings.
# (NRCLex thinks "romance" = joy+fear+sadness, "tension" = anger, "author" = trust ...)
IGNORE_WORDS = set("""
romance tension angst trope tropes author writer times time story plot
character characters novel book books series chapter chapters ending end
murder murders death killer crime war villain mystery thriller horror
magic church god money fiction climax scene scenes like
""".split())

# Phrases whose real meaning the word list gets wrong.
PHRASES = {
    "guilty pleasure": "enjoyable",
    "lost steam": "dull",
    "could not put": "gripping",
    "can not put": "gripping",
    "page turner": "gripping",
}

# Words after these are cancelled ("not great" must not count as joy).
NEGATORS = {"not", "no", "never", "hardly", "barely", "without"}

# Review words that NRCLex does not know. word -> emotion
EXTRA_WORDS = {}
for _w in ("enjoyable enjoyed fun great amazing fantastic wonderful brilliant "
           "beautiful lovely loved delightful charming heartwarming hilarious "
           "funny perfect excellent awesome").split():
    EXTRA_WORDS[_w] = "joy"
for _w in "addictive gripping hooked intriguing captivating compelling engrossing suspenseful".split():
    EXTRA_WORDS[_w] = "anticipation"
for _w in "twist twists shocking unexpected surprising".split():
    EXTRA_WORDS[_w] = "surprise"
for _w in "recommend recommended".split():
    EXTRA_WORDS[_w] = "trust"
for _w in "dull disappointing disappointed disappointment sad heartbreaking depressing tearjerker".split():
    EXTRA_WORDS[_w] = "sadness"
for _w in "annoying frustrating infuriating ridiculous waste".split():
    EXTRA_WORDS[_w] = "anger"
for _w in "scary terrifying creepy chilling".split():
    EXTRA_WORDS[_w] = "fear"
for _w in "boring tedious awful terrible horrible cringe".split():
    EXTRA_WORDS[_w] = "disgust"


def clean_text(text):          # must be identical to clean_text in the notebook
    text = str(text).lower().replace("’", "'")
    text = text.replace("won't", "will not").replace("can't", "can not")
    text = re.sub(r"n't\b", " not", text)
    text = re.sub(r"[^a-z ]", " ", text)
    return " ".join(text.split())


# Clear opinion words. Used to decide positive / negative from the TEXT
# when the ANN model is not available (so a 5-star rating cannot overrule a bad review).
POLARITY_POS_WORDS = set("""
great amazing fantastic wonderful brilliant beautiful lovely loved love delightful
charming heartwarming hilarious funny perfect excellent awesome enjoyable enjoyed
addictive gripping hooked captivating compelling engrossing recommend recommended
good favorite favourite
""".split())
POLARITY_NEG_WORDS = set("""
worst worstly worse bad poor poorly deprecated depreciated awful terrible horrible
boring dull tedious disappointing disappointed disappointment waste annoying
frustrating infuriating ridiculous hate hated weak flat shallow cringe predictable
""".split())

# explicit negative opinion words also give the review an emotion
for _w in "worst worstly worse bad poor poorly deprecated depreciated weak flat shallow hate hated".split():
    EXTRA_WORDS[_w] = "disgust"


def _words_for_emotion(clean):
    """Clean word list: phrases fixed, book-talk removed, negated words dropped."""
    for phrase, replacement in PHRASES.items():
        clean = clean.replace(phrase, replacement)
    kept, skip_next = [], False
    for w in clean.split():
        if skip_next:
            skip_next = False
            continue
        if w in NEGATORS:
            skip_next = True
            continue
        if w in IGNORE_WORDS:
            continue
        kept.append(w)
    return kept


def _pick_emotion(scores, sentiment):
    """
    Choose ONE emotion that agrees with the sentiment:
      positive -> joy / trust / anticipation / surprise
      negative -> sadness / anger / fear / disgust
      neutral  -> "mixed" if both sides are present, else the one side that is
    Ties are broken by the fixed order above (never randomly).
    """
    pos = {e: scores.get(e, 0) for e in POSITIVE_EMOTIONS if scores.get(e, 0) > 0}
    neg = {e: scores.get(e, 0) for e in NEGATIVE_EMOTIONS if scores.get(e, 0) > 0}

    if sentiment == "positive":
        pool = pos
    elif sentiment == "negative":
        pool = neg
    elif pos and neg:                      # neutral / unknown, feelings point both ways
        return "mixed"
    else:
        pool = pos or neg

    if not pool:
        return None
    best = max(pool.values())
    for e in ALL_EMOTIONS:                 # fixed order = stable tie-break
        if pool.get(e) == best:
            return e
    return None


def _score_text(clean):
    """Returns (words, scores) - scores include NRCLex 'positive'/'negative' counts."""
    words = _words_for_emotion(clean)
    scores = {}
    if words and NRCLex is not None:
        text = " ".join(words)
        try:
            e = NRCLex()
            e.load_raw_text(text)
        except TypeError:                  # other NRCLex versions
            e = NRCLex(text)
        scores = dict(e.raw_emotion_scores)

    for w in words:                        # review-specific words NRCLex does not know
        emo = EXTRA_WORDS.get(w)
        if emo:
            scores[emo] = scores.get(emo, 0) + 1
    return words, scores


def get_emotion(clean, sentiment=None):
    """Main emotion of a review (joy, sadness, mixed, ...) or None."""
    words, scores = _score_text(clean)
    if not words:
        return None
    return _pick_emotion({k: v for k, v in scores.items() if k in ALL_EMOTIONS}, sentiment)


def text_polarity(clean):
    """'positive' / 'negative' read from the words of the review, or None if unclear."""
    words, scores = _score_text(clean)
    if not words:
        return None
    pos = scores.get("positive", 0) + 2 * sum(w in POLARITY_POS_WORDS for w in words)
    neg = scores.get("negative", 0) + 2 * sum(w in POLARITY_NEG_WORDS for w in words)
    diff = pos - neg
    if diff >= 1 and (neg == 0 or diff >= 2):
        return "positive"
    if diff <= -1 and (pos == 0 or diff <= -2):
        return "negative"
    return None


def rating_to_sentiment(rating):
    rating = float(rating)
    if rating <= 2:
        return "negative"
    if rating == 3:
        return "neutral"
    return "positive"


def add_sentiment(reviews):
    """
    reviews = list of review dicts from MySQL.
    Adds r["sentiment"] ("positive"/"neutral"/"negative", or None)
    and  r["emotion"]   ("joy", "sadness", "mixed", ... or None) to every review
    and returns the counts, e.g. {"positive": 3, "neutral": 1, "negative": 0}
    """
    counts = {"positive": 0, "neutral": 0, "negative": 0}
    for r in reviews:
        r["sentiment"] = None
        r["emotion"] = None

    with_text = [r for r in reviews if (r.get("review_text") or "").strip()]

    # 1. sentiment from your trained ANN
    if model is not None:
        try:
            if with_text:
                features = cv.transform([clean_text(r["review_text"]) for r in with_text]).toarray()
                predictions = model.predict(features, verbose=0).argmax(axis=1)
                for r, p in zip(with_text, predictions):
                    r["sentiment"] = NAMES[int(p)]
                    counts[r["sentiment"]] += 1
        except Exception as e:
            print("[sentiment] prediction failed:", e)

    # Fallback: if the model is missing / failed, read the TEXT of the review.
    # Only if the text has no clear opinion words, use the star rating
    # (1-2 stars = negative, 3 = neutral, 4-5 = positive).
    for r in with_text:
        if r["sentiment"] is None:
            label = text_polarity(clean_text(r["review_text"]))
            if label is None and r.get("ratings") is not None:
                label = rating_to_sentiment(r["ratings"])
            if label:
                r["sentiment"] = label
                counts[label] += 1

    # 2. emotion that agrees with the sentiment
    for r in with_text:
        try:
            r["emotion"] = get_emotion(clean_text(r["review_text"]), r["sentiment"])
        except Exception as e:
            print("[emotion] failed:", e)

    return counts
