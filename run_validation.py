import csv
import json
from datetime import datetime
from assistant import SupportAssistant
from evaluate import run_evaluation, score_single_case


def run_validation():
    assistant = SupportAssistant("working_knowledge_base.csv")

    with open("validation_test_cases.json", mode="r", encoding="utf-8") as f:
        test_cases = json.load(f)

    rows = []
    log_lines = [
        "Support Knowledge Assistant - Task 03 Validation Run Log",
        f"Run timestamp : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Knowledge base: {assistant.csv_path} ({len(assistant.records)} records, {len(assistant.baseline)} unique patterns)",
        "-" * 65,
    ]

    passed_count = 0

    for tc in test_cases:
        scored = score_single_case(assistant, tc["row"])

        expected_text = (
            f"action={tc['expected_action']} | result={tc['expected_result']} | score={tc['expected_overall_score']}"
        )
        observed_text = (
            f"action={scored['observed_action']} | result={scored['result']} | score={scored['overall_score']}"
        )

        is_pass = (
            scored["observed_action"] == tc["expected_action"]
            and scored["result"] == tc["expected_result"]
            and scored["overall_score"] == tc["expected_overall_score"]
        )
        status = "PASS" if is_pass else "FAIL"
        if is_pass:
            passed_count += 1

        ev_ids = scored["evidence_case_ids"] if scored["evidence_case_ids"] else "None"
        evidence_text = (
            f"sim={scored['similarity_score']}; records=[{ev_ids}]; {scored['evaluator_note']}"
        )

        rows.append({
            "test_id": tc["test_id"],
            "test_case": tc["test_case"],
            "expected": expected_text,
            "observed": observed_text,
            "pass_fail": status,
            "evidence": evidence_text,
        })

        log_lines.append(f"[{tc['test_id']}] {tc['test_case']} ({tc['source']})")
        log_lines.append(f"  Question : {repr(tc['row']['question'])}")
        log_lines.append(f"  Expected : {expected_text}")
        log_lines.append(f"  Observed : {observed_text}")
        log_lines.append(f"  Evidence : {evidence_text}")
        log_lines.append(f"  Result   : {status}")
        log_lines.append("")

    log_lines.append("-" * 65)
    log_lines.append(f"Summary: {passed_count}/{len(test_cases)} validation tests passed.")

    # Save validation-results.csv using the exact columns from original-files/validation-template.csv
    fieldnames = ["test_id", "test_case", "expected", "observed", "pass_fail", "evidence"]
    with open("validation-results.csv", mode="w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    with open("validation_log.txt", mode="w", encoding="utf-8") as f:
        f.write("\n".join(log_lines) + "\n")

    print("\n".join(log_lines))
    print("\nSaved validation-results.csv and validation_log.txt\n")

    # Also run the full Task 03 evaluation so evaluation_table.csv is always up to date
    print("Running full Task 03 evaluation...")
    run_evaluation()


if __name__ == "__main__":
    run_validation()
