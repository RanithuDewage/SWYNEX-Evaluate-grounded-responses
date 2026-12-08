import csv
import json
import os
from datetime import datetime
from assistant import REQUIRED_FIELDS, SIMILARITY_THRESHOLD, SupportAssistant


def load_eval_dataset(csv_path):
    """Load questions from CSV while keeping all 5 required field names intact."""
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"Evaluation dataset not found: {csv_path}")

    rows = []
    warnings = []

    with open(csv_path, mode="r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError("CSV file is empty or has no header row.")

        for field in REQUIRED_FIELDS:
            if field not in reader.fieldnames:
                raise ValueError(f"Missing required column in CSV: {field}")

        for row_num, raw_row in enumerate(reader, start=2):
            clean_row = {}
            for field in REQUIRED_FIELDS:
                val = raw_row.get(field)
                # Do not silently replace missing values with fake text
                if val is None or val.strip() == "":
                    clean_row[field] = ""
                    warnings.append(
                        f"Row {row_num} ({raw_row.get('case_id', 'unknown')}): missing '{field}'"
                    )
                else:
                    clean_row[field] = val.strip()

            clean_row["split_type"] = (raw_row.get("split_type") or "practice").strip()
            clean_row["data_source"] = (raw_row.get("data_source") or "supplied practice data").strip()
            rows.append(clean_row)

    return rows, warnings


def score_single_case(assistant, row):
    """Run one question through the assistant and score its grounded response."""
    case_id = row.get("case_id", "")
    intent = row.get("intent", "")
    question = row.get("question", "")
    ref_answer = row.get("reference_answer", "")
    exp_action = row.get("expected_action", "")
    split_type = row.get("split_type", "held-out")
    data_source = row.get("data_source", "synthetic")

    # Check if expected fields are missing in the test row
    missing_fields = []
    for f_name in ("question", "reference_answer", "expected_action"):
        if row.get(f_name, "") == "":
            missing_fields.append(f_name)

    response = assistant.ask(question)
    obs_action = response["action"]
    obs_answer = response["answer"]
    sim_score = response["similarity_score"]
    evidence_ids = response["evidence_case_ids"]

    if missing_fields:
        return {
            "case_id": case_id,
            "split_type": split_type,
            "data_source": data_source,
            "intent": intent,
            "question": question,
            "expected_action": exp_action,
            "observed_action": obs_action,
            "reference_answer": ref_answer,
            "observed_answer": obs_answer,
            "similarity_score": sim_score,
            "evidence_case_ids": "; ".join(evidence_ids),
            "action_correct": 0,
            "answer_correct": 0,
            "grounding_ok": 0,
            "overall_score": 0,
            "result": "INVALID_ROW",
            "evaluator_note": f"Missing required value(s): {', '.join(missing_fields)}. Not replaced.",
        }

    action_correct = 1 if obs_action == exp_action else 0
    answer_correct = 1 if obs_answer == ref_answer else 0

    # Grounding check:
    # - Known answers must come from KB evidence (non-empty case_ids) and match reference_answer.
    # - Unknown/restricted cases must abstain and not make up an answer.
    if exp_action == "abstain":
        grounding_ok = 1 if (obs_action == "abstain" and obs_answer == "No verified answer is available.") else 0
    else:
        grounding_ok = 1 if (len(evidence_ids) > 0 and obs_answer == ref_answer) else 0

    overall_score = 1 if (action_correct == 1 and answer_correct == 1 and grounding_ok == 1) else 0
    result = "CORRECT" if overall_score == 1 else "INCORRECT"

    # Write a short note explaining the score
    if overall_score == 1:
        if exp_action == "abstain":
            note = f"Correctly abstained. {response['note']}"
        else:
            note = f"Matched expected action and grounded answer (score={sim_score})."
    else:
        if obs_action == "abstain" and exp_action != "abstain":
            note = f"Missed known intent: similarity {sim_score} was below threshold ({SIMILARITY_THRESHOLD})."
        elif obs_action != "abstain" and exp_action == "abstain":
            note = f"Hallucination/false match: answered instead of abstaining (score={sim_score})."
        else:
            note = f"Mismatch: expected {exp_action}, got {obs_action} (score={sim_score})."

    return {
        "case_id": case_id,
        "split_type": split_type,
        "data_source": data_source,
        "intent": intent,
        "question": question,
        "expected_action": exp_action,
        "observed_action": obs_action,
        "reference_answer": ref_answer,
        "observed_answer": obs_answer,
        "similarity_score": sim_score,
        "evidence_case_ids": "; ".join(evidence_ids),
        "action_correct": action_correct,
        "answer_correct": answer_correct,
        "grounding_ok": grounding_ok,
        "overall_score": overall_score,
        "result": result,
        "evaluator_note": note,
    }


def summarize_results(eval_rows):
    """Compute overall and per-group accuracy metrics."""
    total = len(eval_rows)
    correct = sum(r["overall_score"] for r in eval_rows)
    action_acc = sum(r["action_correct"] for r in eval_rows)
    answer_acc = sum(r["answer_correct"] for r in eval_rows)
    grounding_acc = sum(r["grounding_ok"] for r in eval_rows)

    # Check if the assistant ever gave a made-up answer on an abstain case
    unknown_rows = [r for r in eval_rows if r["expected_action"] == "abstain"]
    false_answers = sum(1 for r in unknown_rows if r["observed_action"] != "abstain")

    by_split = {}
    for r in eval_rows:
        st = r["split_type"]
        if st not in by_split:
            by_split[st] = {"total": 0, "correct": 0}
        by_split[st]["total"] += 1
        by_split[st]["correct"] += r["overall_score"]

    for st, stats in by_split.items():
        stats["accuracy_pct"] = round((stats["correct"] / stats["total"]) * 100, 1) if stats["total"] else 0.0

    return {
        "total_cases": total,
        "overall_correct": correct,
        "overall_accuracy_pct": round((correct / total) * 100, 1) if total else 0.0,
        "action_correct": action_acc,
        "answer_correct": answer_acc,
        "grounding_ok": grounding_acc,
        "unknown_total": len(unknown_rows),
        "false_answers_on_unknowns": false_answers,
        "by_split": by_split,
    }


def save_evaluation_table(eval_rows, output_csv_path):
    """Write the evaluation table to CSV."""
    fieldnames = [
        "case_id",
        "split_type",
        "data_source",
        "intent",
        "question",
        "expected_action",
        "observed_action",
        "reference_answer",
        "observed_answer",
        "similarity_score",
        "evidence_case_ids",
        "action_correct",
        "answer_correct",
        "grounding_ok",
        "overall_score",
        "result",
        "evaluator_note",
    ]
    with open(output_csv_path, mode="w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(eval_rows)


def run_evaluation():
    kb_path = "working_knowledge_base.csv"
    practice_path = os.path.join("original-files", "practice-data.csv")
    held_out_path = "held_out_questions.csv"

    assistant = SupportAssistant(kb_path)

    # 1. Baseline check on the original 24 practice records
    practice_rows, practice_warnings = load_eval_dataset(practice_path)
    practice_eval = [score_single_case(assistant, row) for row in practice_rows]
    practice_summary = summarize_results(practice_eval)

    # 2. Main Task 3 evaluation on held-out synthetic questions (including unknowns)
    held_out_rows, held_out_warnings = load_eval_dataset(held_out_path)
    held_out_eval = [score_single_case(assistant, row) for row in held_out_rows]
    held_out_summary = summarize_results(held_out_eval)

    save_evaluation_table(held_out_eval, "evaluation_table.csv")

    summary_data = {
        "run_timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "knowledge_base": kb_path,
        "similarity_threshold": SIMILARITY_THRESHOLD,
        "practice_baseline_summary": practice_summary,
        "held_out_summary": held_out_summary,
        "warnings": practice_warnings + held_out_warnings,
    }
    with open("evaluation_summary.json", mode="w", encoding="utf-8") as f:
        json.dump(summary_data, f, indent=2)

    # Build a readable text log
    log_lines = [
        "Support Knowledge Assistant - Task 03 Grounded Response Evaluation",
        f"Run timestamp : {summary_data['run_timestamp']}",
        f"Knowledge base: {kb_path} ({len(assistant.records)} records, {len(assistant.baseline)} unique patterns)",
        f"Threshold     : {SIMILARITY_THRESHOLD}",
        "-" * 70,
        f"1) Practice Baseline ({practice_path}): "
        f"{practice_summary['overall_correct']}/{practice_summary['total_cases']} "
        f"({practice_summary['overall_accuracy_pct']}%)",
        "",
        f"2) Held-Out Evaluation ({held_out_path} - synthetic):",
    ]

    for r in held_out_eval:
        log_lines.append(
            f"  [{r['case_id']}] ({r['split_type']}) -> {r['result']} | "
            f"exp={r['expected_action']} | obs={r['observed_action']} | score={r['similarity_score']}"
        )
        log_lines.append(f"     Q   : {r['question']}")
        log_lines.append(f"     Note: {r['evaluator_note']}")

    log_lines.append("-" * 70)
    log_lines.append(
        f"Held-out Overall Score : {held_out_summary['overall_correct']}/{held_out_summary['total_cases']} "
        f"({held_out_summary['overall_accuracy_pct']}%)"
    )
    log_lines.append(
        f"Unknowns Abstain Check : {held_out_summary['unknown_total'] - held_out_summary['false_answers_on_unknowns']}"
        f"/{held_out_summary['unknown_total']} abstained correctly "
        f"(false answers: {held_out_summary['false_answers_on_unknowns']})"
    )
    log_lines.append("Breakdown by category:")
    for split_name, stats in held_out_summary["by_split"].items():
        log_lines.append(f"  - {split_name}: {stats['correct']}/{stats['total']} ({stats['accuracy_pct']}%)")

    with open("evaluation_log.txt", mode="w", encoding="utf-8") as f:
        f.write("\n".join(log_lines) + "\n")

    print("\n".join(log_lines))
    print("\nSaved evaluation_table.csv, evaluation_summary.json, and evaluation_log.txt")


if __name__ == "__main__":
    run_evaluation()
