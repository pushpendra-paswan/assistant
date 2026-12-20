"""Score the assistant's RAG answers with Ragas and save the results.

Quick run:  docker compose run --rm eval python -m eval.run_ragas --limit 3 --label quick
Full run:   docker compose run --rm eval python -m eval.run_ragas --label baseline

The script starts the app's real setup (the lifespan), creates a test user, uploads
the two sample PDFs, asks every question of eval/dataset.jsonl in its own thread
and scores the last answer. At the end it deletes the test user and everything
that belongs to them, also after an error.
"""

import argparse
import asyncio
import json
import re
import secrets
from datetime import date
from pathlib import Path

from langchain_core.messages import HumanMessage
from langgraph.graph.state import CompiledStateGraph
from openai import AsyncOpenAI
from ragas.embeddings import OpenAIEmbeddings
from ragas.llms import llm_factory
from ragas.metrics.collections import (
    AnswerAccuracy,
    AnswerRelevancy,
    ContextPrecision,
    ContextRecall,
    Faithfulness,
)

from app.ai.graph import Context
from app.config import settings
from app.database import SessionLocal
from app.main import app, lifespan
from app.repositories import user_repository
from app.services import auth_service, document_service
from app.services.chat_service import REPLY_TIMEOUT_SECONDS

DATASET_PATH = Path("eval/dataset.jsonl")
RESULTS_FOLDER = Path("eval/results")
SAMPLE_FILES = [Path("samples/company_handbook.pdf"), Path("samples/product_catalog.pdf")]
EVAL_EMAIL = "eval@example.com"

# One judge call checks a few sentences and normally takes a few seconds. After
# 60 s it is stuck. Judging changes no data, so it is safe to retry, as the app
# does with its own model calls.
JUDGE_TIMEOUT_SECONDS = 60
JUDGE_MAX_RETRIES = 2

# The line above each chunk in a search_documents result, for example
# "[product_catalog.pdf, page 3]". See app/ai/tools.py.
SOURCE_LINE = re.compile(r"\[.+, page \d+\]")

ANSWER_RELEVANCY_CATEGORIES = ["factual", "exact", "multi_part", "follow_up", "general"]
METRIC_NAMES = [
    "faithfulness",
    "context_precision",
    "context_recall",
    "answer_relevancy",
    "answer_accuracy",
    "citation_hit",
    "search_correct",
]


async def clean_up(graph: CompiledStateGraph, rows: list[dict]) -> None:
    """Delete the test user, their facts and the thread of every question.

    Runs before and after each run, so it also removes what a killed run left.
    """
    # Every question's thread, also of the questions that --limit skipped.
    for row in rows:
        await graph.checkpointer.adelete_thread(f"eval-{row['id']}")
    async with SessionLocal() as session:
        user = await user_repository.get_by_email(session, EVAL_EMAIL)
        if user is None:
            return
        # The store is not part of our tables, so deleting the user does not
        # delete their facts.
        namespace = ("memories", str(user.id))
        for item in await graph.store.asearch(namespace, limit=1000):
            await graph.store.adelete(namespace, item.key)
        # The database deletes the user's documents and chunks with the user.
        await session.delete(user)
        await session.commit()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Score the assistant's RAG answers with Ragas.")
    parser.add_argument("--limit", type=int, help="only the first N questions, for a quick run")
    parser.add_argument("--label", default="run", help="part of the results file name")
    parser.add_argument("--concurrency", type=int, default=4, help="questions at the same time")
    parser.add_argument("--judge-model", default=settings.chat_model, help="model that scores")
    args = parser.parse_args()

    all_rows = []
    for line in DATASET_PATH.read_text().splitlines():
        if line.strip():
            all_rows.append(json.loads(line))
    rows = all_rows
    if args.limit:
        rows = all_rows[: args.limit]

    # The judge and its embeddings. AnswerRelevancy needs the embeddings to
    # compare the question with questions written from the answer.
    client = AsyncOpenAI(
        api_key=settings.openai_api_key.get_secret_value(),
        timeout=JUDGE_TIMEOUT_SECONDS,
        max_retries=JUDGE_MAX_RETRIES,
    )
    judge = llm_factory(args.judge_model, client=client)
    judge_embeddings = OpenAIEmbeddings(client=client, model=settings.embedding_model)
    faithfulness = Faithfulness(llm=judge)
    context_precision = ContextPrecision(llm=judge)
    context_recall = ContextRecall(llm=judge)
    answer_relevancy = AnswerRelevancy(llm=judge, embeddings=judge_embeddings)
    answer_accuracy = AnswerAccuracy(llm=judge)

    # The app's real startup: MCP tools, connection pool, checkpointer, store and graph.
    async with lifespan(app):
        graph = app.state.graph
        await clean_up(graph, all_rows)
        try:
            async with SessionLocal() as session:
                # The password is never used, nobody logs in as this user.
                user = await auth_service.register_user(
                    session, EVAL_EMAIL, secrets.token_urlsafe(16)
                )
                user_id = user.id
                for path in SAMPLE_FILES:
                    await document_service.create_document(
                        session, user_id, path.name, path.read_bytes()
                    )
            print(f"Uploaded {len(SAMPLE_FILES)} documents. Asking {len(rows)} questions.")

            # At most this many questions are answered and scored at the same time.
            semaphore = asyncio.Semaphore(args.concurrency)

            async def ask_and_score(row: dict) -> dict:
                async with semaphore:
                    # A new thread for each question. The history is sent first, one
                    # message at a time, as a user would. The graph is called directly,
                    # so no rate limit counts these messages.
                    config = {"configurable": {"thread_id": f"eval-{row['id']}"}}
                    for message in row["history"] + [row["question"]]:
                        async with asyncio.timeout(REPLY_TIMEOUT_SECONDS):
                            state = await graph.ainvoke(
                                {"messages": [HumanMessage(message)]},
                                config,
                                context=Context(user_id=user_id),
                            )
                    messages = state["messages"]

                    # Only the messages after the last user message belong to the answer.
                    last_user_index = 0
                    for index, message in enumerate(messages):
                        if message.type == "human":
                            last_user_index = index
                    answer_messages = messages[last_user_index + 1 :]
                    response = messages[-1].text

                    # Each search result holds several chunks, each starting with its
                    # source line. Ragas needs them one by one.
                    searched = False
                    retrieved_contexts = []
                    for message in answer_messages:
                        if message.type == "ai":
                            for tool_call in message.tool_calls:
                                if tool_call["name"] == "search_documents":
                                    searched = True
                        if message.type == "tool" and message.name == "search_documents":
                            chunk_lines = []
                            for line in message.text.splitlines():
                                if SOURCE_LINE.fullmatch(line) and chunk_lines:
                                    retrieved_contexts.append("\n".join(chunk_lines).strip())
                                    chunk_lines = []
                                chunk_lines.append(line)
                            # The last chunk, unless the result had none ("No documents found.").
                            if chunk_lines and SOURCE_LINE.fullmatch(chunk_lines[0]):
                                retrieved_contexts.append("\n".join(chunk_lines).strip())

                    # For a follow-up, the judge needs the earlier messages to know
                    # what "And the HX-202?" asks.
                    user_input = "\n".join(row["history"] + [row["question"]])
                    reference = row["reference"]
                    category = row["category"]

                    # Which metrics fit this question. The references of unanswerable
                    # questions say that the documents do not contain the answer, so
                    # there is nothing in the chunks to compare them with.
                    metric_names = []
                    coroutines = []
                    if retrieved_contexts and category != "unanswerable":
                        metric_names.append("faithfulness")
                        coroutines.append(
                            faithfulness.ascore(
                                user_input=user_input,
                                response=response,
                                retrieved_contexts=retrieved_contexts,
                            )
                        )
                        metric_names.append("context_precision")
                        coroutines.append(
                            context_precision.ascore(
                                user_input=user_input,
                                reference=reference,
                                retrieved_contexts=retrieved_contexts,
                            )
                        )
                        metric_names.append("context_recall")
                        coroutines.append(
                            context_recall.ascore(
                                user_input=user_input,
                                retrieved_contexts=retrieved_contexts,
                                reference=reference,
                            )
                        )
                    if category in ANSWER_RELEVANCY_CATEGORIES:
                        metric_names.append("answer_relevancy")
                        coroutines.append(
                            answer_relevancy.ascore(user_input=user_input, response=response)
                        )
                    if category != "general":
                        metric_names.append("answer_accuracy")
                        coroutines.append(
                            answer_accuracy.ascore(
                                user_input=user_input, response=response, reference=reference
                            )
                        )

                    # A failed judge call gives no score for that metric, and the
                    # error is saved, so one bad answer from the judge does not stop the run.
                    scores = {}
                    errors = []
                    results = await asyncio.gather(*coroutines, return_exceptions=True)
                    for name, result in zip(metric_names, results, strict=True):
                        if isinstance(result, Exception):
                            scores[name] = None
                            errors.append(f"{name}: {result!r}")
                        else:
                            scores[name] = float(result.value)

                    # Our own checks, without a model. 1.0 is a pass, 0.0 a fail.
                    if row["expected_sources"]:
                        cited_all = True
                        for source in row["expected_sources"]:
                            # The text after each mention of the file, up to the closing
                            # bracket or the end of the line, for example ", pages 5 and 3"
                            # in "(product_catalog.pdf, pages 5 and 3)".
                            cited = False
                            pattern = re.escape(source["filename"]) + r"[^)\n]*"
                            for mention in re.finditer(pattern, response):
                                if re.search(rf"\b{source['page']}\b", mention.group()):
                                    cited = True
                            if not cited:
                                cited_all = False
                        scores["citation_hit"] = float(cited_all)
                    if category == "general":
                        scores["search_correct"] = float(not searched)
                    else:
                        scores["search_correct"] = float(searched)

                    # One number per question, to find the weakest ones.
                    values = []
                    for value in scores.values():
                        if value is not None:
                            values.append(value)
                    mean_score = None
                    if values:
                        mean_score = sum(values) / len(values)

                    print(f"  {row['id']}: done")
                    return {
                        "id": row["id"],
                        "category": category,
                        "question": row["question"],
                        "history": row["history"],
                        "reference": reference,
                        "expected_sources": row["expected_sources"],
                        "response": response,
                        "searched": searched,
                        "retrieved_contexts": retrieved_contexts,
                        "scores": scores,
                        "mean_score": mean_score,
                        "errors": errors,
                    }

            # If one question fails, the task group stops the others before the
            # clean-up, so nothing writes to a user that is being deleted.
            tasks = []
            async with asyncio.TaskGroup() as task_group:
                for row in rows:
                    tasks.append(task_group.create_task(ask_and_score(row)))
            question_results = []
            for task in tasks:
                question_results.append(task.result())
        finally:
            await clean_up(graph, all_rows)
            print("Deleted the test user, their documents, facts and threads.")

    # Averages per metric, over the questions that have that metric.
    groups = {"overall": question_results}
    for result in question_results:
        if result["category"] not in groups:
            groups[result["category"]] = []
        groups[result["category"]].append(result)
    averages = {}
    for group_name, group_results in groups.items():
        averages[group_name] = {}
        for metric in METRIC_NAMES:
            values = []
            for result in group_results:
                value = result["scores"].get(metric)
                if value is not None:
                    values.append(value)
            if values:
                averages[group_name][metric] = round(sum(values) / len(values), 3)
            else:
                averages[group_name][metric] = None

    # The commit the app code comes from. The image has no git, so read the files.
    head = Path(".git/HEAD").read_text().strip()
    commit = head
    if head.startswith("ref: "):
        commit = Path(".git", head.removeprefix("ref: ")).read_text().strip()

    output = {
        "date": date.today().isoformat(),
        "label": args.label,
        "commit": commit,
        "chat_model": settings.chat_model,
        "embedding_model": settings.embedding_model,
        "judge_model": args.judge_model,
        "dataset_lines": len(all_rows),
        "questions_run": len(rows),
        "averages": averages,
        "questions": question_results,
    }
    RESULTS_FOLDER.mkdir(exist_ok=True)
    results_path = RESULTS_FOLDER / f"{date.today().isoformat()}_{args.label}.json"
    results_path.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n")

    # A table of the averages, one row per category. "-" means the metric does
    # not apply to that category.
    short_names = ["faith", "ctx_prec", "ctx_rec", "ans_rel", "ans_acc", "cite", "search"]
    print()
    header = f"{'category':<14}{'n':>4}"
    for name in short_names:
        header += f"{name:>10}"
    print(header)
    for group_name, group_results in groups.items():
        line = f"{group_name:<14}{len(group_results):>4}"
        for metric in METRIC_NAMES:
            value = averages[group_name][metric]
            if value is None:
                line += f"{'-':>10}"
            else:
                line += f"{value:>10.3f}"
        print(line)

    # The weakest questions, with their scores, to see what to look at first.
    scored_results = []
    for result in question_results:
        if result["mean_score"] is not None:
            scored_results.append(result)
    scored_results.sort(key=lambda result: result["mean_score"])
    print("\nLowest 5 questions:")
    for result in scored_results[:5]:
        print(f"  {result['id']} ({result['mean_score']:.2f}): {result['question']}")
        print(f"    scores: {result['scores']}")
        if result["errors"]:
            print(f"    errors: {result['errors']}")
    print(f"\nSaved {results_path}")


if __name__ == "__main__":
    asyncio.run(main())
