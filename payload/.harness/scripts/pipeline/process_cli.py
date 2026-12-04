from __future__ import annotations
import argparse
import json
import os
import sys
from ci_common import forge, msg
from text_templates import fill, variables
from manifest import METHODOLOGY, harness_file
from process_config import agent_prompts, agent_session, agent_text, agent_values, fallback, passes, phrase, phrases, process_entries, selected_runner, session
from process_validation import check_tool_copies, check_contract, check_docs_free_of_markers, check_fact_copies, check_fallback, check_gitlab_root, check_installed_manifest, check_kinds, check_paths, check_prompts, check_review, check_workflow, diverged


def emit_fallback() -> int:
    from manifest import methodology

    print(f"label={methodology('review.labels.local')}")
    print(f"mark={methodology('tokens.localRound')}")
    for key in ("script", "waitMinutes", "pollMinutes", "retries", "timeoutMinutes"):
        print(f"{key}={fallback(key)}")
    return 0


def given() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key in variables()}


def emit_agent(name: str) -> int:
    fields, prompt = agent_session(name, given())
    for key, value in fields.items():
        print(f"{key}={value}")
    print("prompt<<PIPELINE_PROMPT_EOF")
    print(prompt.rstrip("\n"))
    print("PIPELINE_PROMPT_EOF")
    return 0


def emit_provider(name: str) -> int:
    if not any(entry["id"] == name for entry in agent_prompts()):
        raise ValueError(msg("pipeline_no_agent_runner", name))
    print(selected_runner(name)["kind"])
    return 0


def emit_prompt(name: str) -> int:
    entry = next((item for item in agent_prompts() if item["id"] == name), None)
    if entry is not None:
        text = agent_text(entry, selected_runner(name))
    elif name in phrases():
        text = phrase(name)
    else:
        print(msg("pipeline_no_prompt_id", name), file=sys.stderr)
        return 1
    print(fill(text, {**given(), **(agent_values(entry) if entry is not None else {})}, os.environ).rstrip("\n"))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=msg("process_cli"))
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--emit-pass", metavar="ID", help=msg("process_cli_pass"))
    group.add_argument("--emit-fallback", action="store_true", help=msg("process_cli_fallback"))
    group.add_argument("--emit-prompt", metavar="ID", help=msg("process_cli_prompt"))
    group.add_argument("--emit-agent", metavar="ID", help=msg("process_cli_agent"))
    served = [entry["id"] for entry in agent_prompts()] if os.path.exists(harness_file(METHODOLOGY)) else None
    group.add_argument("--emit-provider", choices=served, help=msg("process_cli_provider"))
    parser.add_argument("--change", default="", metavar="N", help=msg("process_cli_change"))
    parser.add_argument("--provider", default="", metavar="KIND", help=msg("process_cli_pass_provider"))
    args = parser.parse_args()

    emitting = args.emit_pass or args.emit_fallback or args.emit_prompt or args.emit_agent or args.emit_provider
    if not os.path.exists(harness_file(METHODOLOGY)):
        print(msg("pipeline_no_manifest"),
              file=sys.stderr if emitting else sys.stdout)
        return 1

    problems: list[str] = []
    check_contract(problems)
    if problems:
        return diverged(problems)

    try:
        if args.emit_pass:
            values = given()
            print(json.dumps(session(args.emit_pass, forge.change_link(args.change) if args.change else "",
                                     values.get("ReviewInput", ""), values.get("ReviewDecided", ""), args.provider),
                             ensure_ascii=False))
            return 0
        if args.emit_fallback:
            return emit_fallback()
        if args.emit_prompt:
            return emit_prompt(args.emit_prompt)
        if args.emit_agent:
            return emit_agent(args.emit_agent)
        if args.emit_provider:
            return emit_provider(args.emit_provider)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1

    check_gitlab_root(problems)
    check_installed_manifest(problems)
    if not passes() or not process_entries():
        print(msg("pipeline_manifest_empty"), file=sys.stderr)
        return 1

    check_paths(problems)
    check_review(problems)
    check_workflow(problems)
    check_fallback(problems)
    check_kinds(problems)
    check_prompts(problems)
    check_docs_free_of_markers(problems)
    check_fact_copies(problems)
    check_tool_copies(problems)

    if problems:
        return diverged(problems)

    steps = sum(len(p.get("steps", [])) for p in process_entries())
    print(msg("pipeline_clean", steps, len(passes())))
    return 0
