import os
import re
from functools import lru_cache

import joblib
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
import streamlit as st
from nltk.stem import SnowballStemmer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix
from sklearn.model_selection import train_test_split
from sklearn.naive_bayes import MultinomialNB
from sklearn.svm import LinearSVC

st.set_page_config(page_title="Fake News Detection", page_icon="📰", layout="wide")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(BASE_DIR, "model.joblib")
DATA_FILES = ["WELFake_Dataset.csv", "WELFake_Dataset.zip"]  # looked up in the same folder

# Set a number like 20000 to train on a random sample (much faster). None = use all rows.
SAMPLE_SIZE = None

stemmer = SnowballStemmer("english")
NON_ALNUM = re.compile("[^a-zA-Z0-9]")


@lru_cache(maxsize=None)
def stem_word(word: str) -> str:
    """Stemming is slow, so each distinct word is stemmed only once and remembered."""
    return stemmer.stem(word)


def clean(text: str) -> str:
    words = NON_ALNUM.sub(" ", str(text)).lower().split()
    return " ".join(stem_word(w) for w in words if len(w) >= 3)


def find_dataset():
    for name in DATA_FILES:
        path = os.path.join(BASE_DIR, name)
        if os.path.exists(path):
            return path
    return None


def train_from_csv(path: str):
    df = pd.read_csv(path)  # .zip is detected automatically

    if "Unnamed: 0" in df.columns:
        df = df.drop("Unnamed: 0", axis=1)
    df = df.dropna(subset=["text"])
    df["title"] = df["title"].fillna("")
    df["content"] = df["title"] + " " + df["text"]
    df = df[["content", "label"]].drop_duplicates(subset="content")
    df["label"] = df["label"].map({0: 1, 1: 0})  # 1 = real, 0 = fake

    if SAMPLE_SIZE and len(df) > SAMPLE_SIZE:
        df = df.sample(SAMPLE_SIZE, random_state=41)

    df["clean"] = df["content"].apply(clean)

    xtrain, xtest, ytrain, ytest = train_test_split(
        df["clean"], df["label"], test_size=0.3, random_state=41
    )
    vec = TfidfVectorizer(stop_words="english", max_features=5000)
    vec_xtrain = vec.fit_transform(xtrain)
    vec_xtest = vec.transform(xtest)

    models = {
        "Logistic Regression": LogisticRegression(max_iter=1000),
        "Linear SVM": LinearSVC(),
        "Multinomial Naive Bayes": MultinomialNB(),
    }
    accuracies, cms = {}, {}
    for name, model in models.items():
        model.fit(vec_xtrain, ytrain)
        pred = model.predict(vec_xtest)
        accuracies[name] = accuracy_score(ytest, pred)
        cms[name] = confusion_matrix(ytest, pred)

    return {
        "vec": vec, "models": models, "accuracies": accuracies, "cms": cms,
        "n_rows": len(df),
        "n_real": int((df["label"] == 1).sum()),
        "n_fake": int((df["label"] == 0).sum()),
        "sample": df[["content", "label"]].head(20),
    }


@st.cache_resource(show_spinner="Loading model (first run trains on the CSV and can take several minutes)...")
def load_artifacts():
    # Fast path: model already trained and saved
    if os.path.exists(MODEL_PATH):
        return joblib.load(MODEL_PATH)

    # First run: train from the CSV in the folder, then save for next time
    data_path = find_dataset()
    if data_path is None:
        return None
    art = train_from_csv(data_path)
    joblib.dump(art, MODEL_PATH, compress=3)
    return art


def plot_confusion_matrix(cm, title):
    fig, ax = plt.subplots(figsize=(3, 2.4))
    sns.heatmap(
        cm, annot=True, fmt="d", cmap="Blues", cbar=False,
        annot_kws={"size": 8},
        xticklabels=["Fake", "Real"], yticklabels=["Fake", "Real"], ax=ax,
    )
    ax.set_xlabel("Predicted", fontsize=8)
    ax.set_ylabel("Actual", fontsize=8)
    ax.set_title(title, fontsize=9)
    ax.tick_params(labelsize=8)
    fig.tight_layout()
    return fig


st.title("📰 Fake News Detection")
st.caption("WELFake dataset · TF-IDF features · Logistic Regression, Linear SVM and Naive Bayes")

art = load_artifacts()
if art is None:
    st.error("WELFake_Dataset.csv not found. Put it in the same folder as app.py and refresh.")
    st.stop()

vec, models = art["vec"], art["models"]

st.sidebar.title("Settings")
model_name = st.sidebar.selectbox(
    "Model used for prediction", list(models.keys()), index=1  # Linear SVM default
)

tab_predict, tab_perf = st.tabs(["🔍 Predict", "📊 Model performance"])

with tab_predict:
    st.subheader("Check a news article")
    news_text = st.text_area(
        "Paste the news title and text here", height=250, placeholder="Paste an article..."
    )

    if st.button("Analyze", type="primary"):
        if not news_text.strip():
            st.warning("Please enter some text first.")
        else:
            model = models[model_name]
            features = vec.transform([clean(news_text)])
            result = model.predict(features)[0]

            if result == 1:
                st.success("✅ REAL news")
            else:
                st.error("🚨 FAKE news")

            if hasattr(model, "predict_proba"):
                proba = model.predict_proba(features)[0]
                c1, c2 = st.columns(2)
                c1.metric("Fake probability", f"{proba[0]:.1%}")
                c2.metric("Real probability", f"{proba[1]:.1%}")
            else:
                score = model.decision_function(features)[0]
                st.caption(f"SVM decision score: {score:.3f} (above 0 = real, below 0 = fake)")

with tab_perf:
    st.subheader("Accuracy on the test set (30% split)")
    acc_df = (
        pd.DataFrame({"Model": art["accuracies"].keys(), "Accuracy": art["accuracies"].values()})
        .sort_values("Accuracy", ascending=False)
        .reset_index(drop=True)
    )
    acc_df["Accuracy"] = acc_df["Accuracy"].map("{:.4f}".format)
    st.dataframe(acc_df, use_container_width=True, hide_index=True)

    st.subheader("Confusion matrix")
    cm_model = st.selectbox("Choose a model", list(models.keys()), index=1, key="cm_model")
    st.pyplot(plot_confusion_matrix(art["cms"][cm_model], f"{cm_model} Confusion Matrix"), use_container_width=False)