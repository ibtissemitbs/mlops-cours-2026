"""Charge et indexe les documents dans Qdrant."""

import argparse
from pathlib import Path

from langchain_community.document_loaders import PyPDFLoader, TextLoader
from langchain_qdrant import QdrantVectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter

from config import COLLECTION, RAG_DIR, REPO_ROOT, get_embeddings, qdrant_location


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-labs", action="store_true")
    parser.add_argument("--project", action="store_true")
    args = parser.parse_args()

    if args.project:
        files = [REPO_ROOT / "README.md", REPO_ROOT / "dataset.yaml"]
        files += sorted(REPO_ROOT.glob("model-card/*.md"))
        files += sorted(REPO_ROOT.glob("docs/**/*.md"))
    else:
        files = sorted((RAG_DIR / "docs").glob("*.pdf"))
        files += sorted((RAG_DIR / "docs").glob("*.md"))
        if args.with_labs:
            files += sorted(REPO_ROOT.glob("labs/*/README.md"))

    docs = []
    files = [path for path in files if path.is_file()]
    for path in files:
        print(f"Lecture : {path.relative_to(REPO_ROOT)}")
        if path.suffix.lower() == ".pdf":
            docs.extend(PyPDFLoader(str(path)).load())
        else:
            docs.extend(TextLoader(str(path), encoding="utf-8").load())

    if not docs:
        raise SystemExit("Aucun document trouvé.")
    print(f"Documents chargés : {len(files)} fichiers, {len(docs)} pages/documents")

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=150,
        separators=["\n## ", "\n### ", "\n\n", "\n", ". ", " ", ""],
    )
    chunks = splitter.split_documents(docs)
    for chunk in chunks:
        chunk.metadata["source"] = str(
            Path(chunk.metadata["source"]).resolve().relative_to(REPO_ROOT)
        )
    print(f"Passages générés : {len(chunks)}")

    QdrantVectorStore.from_documents(
        documents=chunks,
        embedding=get_embeddings(),
        collection_name=COLLECTION,
        force_recreate=True,
        **qdrant_location(),
    )
    print(f"Indexation terminée : {len(chunks)} passages dans {COLLECTION}")


if __name__ == "__main__":
    main()
