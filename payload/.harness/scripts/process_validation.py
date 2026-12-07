from __future__ import annotations
import functools
import ast
import dataclasses
import glob
import json
import os
import re
import sys
import tomllib
from ci_common import HARNESS_BLOCK, LOCK, READY_STATUS, ROOT, forge, git, heading_anchor, methodology, msg, platform_messages, processes, rules_by_id, step_docs, title_key, workflow, workflow_files
from kit_paths import visible_path
from manifest import METHODOLOGY, catalog as manifest_catalog, event_readers, methodology as manifest_methodology, harness_file, module_paths, problems as manifest_problems, project as manifest_project, rule_records
from message_format import load as load_messages
import pipeline_engine as engine
import facts_release
import pipeline_facts
from pipeline_state import Blocked
import text_templates
from agent_provider import KINDS
from process_config import PHRASES, RUNNER_KINDS, review_prompt, agent_prompts, fallback, marker, passes, phrases, pass_values, prompt_text, tools
from text_templates import fill
from review_policy import round_paths

KIT_CODE = ".harness/kit"
PROMPT_NAME = re.compile(r"""["']([a-z][\w-]*/[\w-]+)["']""")
PROMPT_LINK = re.compile(r"\]\(([^)#\s]+\.md)")

ENGINE_FLAGS = ("session", "done", "run", "wait", "background", "leave", "report", "delegate", "resume")
REQUIRED_PHRASES = ("decided-missing", "decided-empty", "decided-cut", "decided-resolved", "input-missing",
                    "input-diff", "input-context", "input-context-cut", "local-context-missing")

JOB_LINE = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")
GITLAB_JOB_LINE = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.-]*):\s*$")
RELATIVE_LINK = re.compile(r"\]\((?![a-z][a-z0-9+.-]*:)")

GITLAB_KEYS = {"default", "include", "stages", "variables", "workflow", "image", "services", "cache",
               "before_script", "after_script"}

ROUND_CALL = re.compile(r"\.harness/kit/scripts/review/review-round\.py[ \t]+(prepare|pass|guard)\b(?:[ \t]+([A-Za-z0-9_-]+))?")

PIPELINE_CALL = re.compile(r'^[ \t]+(?:run:[ \t]+|-[ \t]+)?'
                           r'(?:python3|(?:\./)?\.harness/hooks/python\.cmd|'
                           r'"\$(?:GITHUB_WORKSPACE|CI_PROJECT_DIR)/\.harness/hooks/python\.cmd")[ \t]+'
                           r"\.harness/kit/scripts/pipeline/pipeline-run\.py[ \t]+(audit|check-ready)\b([^\n]*)", re.M)

DEFER = re.compile(r"review-round\.py[ \t]+pass\b[^\n]*--defer-publish\b")
COLLECT = re.compile(r"review-round\.py[ \t]+guard\b[^\n]*--publish-deferred\b")

PUBLISH_GROUP = "harness-review-$HARNESS_REVIEW-publish"
RESOURCE_GROUP = re.compile(r"^[ \t]+resource_group:[ \t]*['\"]?([^'\"\s#]+)", re.M)

PREPARE_JOB = re.compile(r"--prepare-job[=\s]+[\"']?([A-Za-z0-9_-]+)")

CHECKOUT = re.compile(r"uses:[ \t]*actions/checkout@")
BASE_REF = re.compile(r"ref:[ \t]*\$\{\{[ \t]*github\.event\.pull_request\.base\.sha(?:[ \t]*\|\|[ \t]*github\.workflow_sha)?[ \t]*\}\}")
NO_CREDENTIALS = re.compile(r"persist-credentials:[ \t]*false")

HEAD_REFS = ("pull_request.head.", "github.head_ref", "github.sha", "refs/pull/", "refs/merge-requests/",
             "CI_MERGE_REQUEST_SOURCE")

GITLAB_GATE = re.compile(r"if:[ \t]*\$HARNESS_REVIEW\b")
GITLAB_OWN_RULE = re.compile(r"^\s*-?\s*if:\s*['\"]?\$HARNESS_PIPELINE\s*==\s*null['\"]?\s*$", re.M)

LIST_ITEM = re.compile(r"^(\s*)-\s")
ROOT_KEY = re.compile(r"^([^\s#-][^:\n]*):", re.M)

OPEN_TOOLS = re.compile(r"Bash\(|mcp__")

KEEP_ON_COMMIT = re.compile(r"^[ \t]+on_new_commit:[ \t]*none\b", re.M)

EFFORTS = {level for spec in KINDS.values() for level in spec.get("efforts", {})}

FIELD_REFERENCE = re.compile(r"\b(?:processes|pipelines|policies|review|tokens|runners|rules)(?:\.[A-Za-z0-9_*~-]+|\[[A-Za-z0-9_*~-]*\])+")

STEP_HEADING = re.compile(r"^#{1,6}[ ]+`?([^` ]+)`?[ ]*$")


def anchor(heading: str) -> str:
    return heading_anchor(heading.strip().lstrip("#").strip())


def anchors_of(path: str) -> set[str]:
    try:
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return set()
    return {anchor(line) for line in lines if line.startswith("#")}


@functools.cache
def absent() -> frozenset[str]:
    try:
        with open(harness_file("state/absent.json"), encoding="utf-8") as handle:
            return frozenset(visible_path(path) for path in json.load(handle))
    except (OSError, ValueError):
        return frozenset()


def check_target(target: str, where: str, problems: list[str]) -> None:
    if not isinstance(target, str):
        problems.append(msg("pipeline_contract_field", where))
        return
    path, _, fragment = target.partition("#")
    if not path:
        problems.append(msg("pipeline_path_unset", where))
        return
    if path.startswith("https://"):
        return
    if path in absent():
        return
    if not os.path.exists(os.path.join(ROOT, path)):
        problems.append(msg("pipeline_path_missing", where, path))
        return
    if fragment and path.endswith(".md") and fragment not in anchors_of(path):
        problems.append(msg("pipeline_anchor_missing", where, target))


def check_calls(path: str, where: str, problems: list[str]) -> None:
    if not path.startswith(".github/workflows/"):
        return
    for job, body in ci_jobs(path).items():
        if re.search(r"^[ \t]+steps:", body, re.M):
            continue
        called = re.search(r"^[ \t]+uses:[ \t]*['\"]?\./([^'\"\s]+)", body, re.M)
        if called and not os.path.exists(os.path.join(ROOT, called.group(1))):
            problems.append(msg("pipeline_call_missing", where, path, job, called.group(1)))


def check_paths(problems: list[str]) -> None:
    for name, process in processes().items():
        where = msg("pipeline_where_pipeline", name)
        check_target(process["doc"], where, problems)
        for step in process["steps"]:
            step_where = msg("pipeline_where_step", where, step["id"])
            check_target(step["doc"], step_where, problems)
            for item in step.get("readiness", []):
                if item.get("doc"):
                    check_target(item["doc"], msg("pipeline_where_readiness", step_where, item["id"]), problems)
            if step.get("workflow"):
                path = workflow(step["workflow"])
                check_target(path, msg("pipeline_where_gate", step_where), problems)
                check_calls(path, msg("pipeline_where_gate", step_where), problems)

    review = methodology("review")
    check_target(review["doc"], msg("pipeline_where_review"), problems)
    check_target(workflow(review["workflow"]), msg("pipeline_where_review_workflow"), problems)
    check_target(review_prompt("common"), msg("pipeline_where_review_common"), problems)
    check_target(review["verdict"], msg("pipeline_where_review_verdict"), problems)
    check_target(PHRASES, msg("pipeline_where_phrases"), problems)
    for entry in passes():
        where = msg("pipeline_where_pass", entry["id"])
        check_target(entry["prompt"], msg("pipeline_where_pass_prompt", where), problems)
        check_prompt(entry, where, problems)

    check_target(fallback("doc"), msg("pipeline_where_fallback"), problems)
    check_target(fallback("script"), msg("pipeline_where_fallback_runner"), problems)
    check_target(review_prompt("local"), msg("pipeline_where_fallback_prompt"), problems)
    for rule in rules_by_id().values():
        if "off" in rule:
            continue
        for path in (rule["doc"], *([rule["gate"]] if rule.get("gate") else [])):
            check_target(path, msg("pipeline_where_rule", rule["id"]), problems)
    for name in ("findings", "size", "authorship", "issues"):
        check_target(methodology(f"policies.{name}")["doc"], msg("pipeline_where_policy", name), problems)


def check_prompt(entry: dict, where: str, problems: list[str]) -> None:
    try:
        text = prompt_text(entry)
    except OSError:
        return

    word = marker(entry["id"])
    if word and word in text:
        problems.append(msg("pipeline_prompt_marker_copy", where))
    if "${ReviewType}" not in text:
        problems.append(msg("pipeline_prompt_marker_missing", where))

    if RELATIVE_LINK.search(text):
        problems.append(msg("pipeline_prompt_relative_link", where))

    if "${ReviewDecided}" not in text:
        problems.append(msg("pipeline_prompt_no_decided", where))

    if "${ReviewInput}" not in text:
        problems.append(msg("pipeline_prompt_no_input", where))

    try:
        fill(text, pass_values(entry))
    except ValueError as error:
        problems.append(f"{where}: {error}")


def check_fallback(problems: list[str]) -> None:
    wait, work = fallback("waitMinutes"), fallback("timeoutMinutes")
    if wait < work:
        problems.append(msg("pipeline_fallback_wait_short", wait, work))

    labels = methodology("review")["labels"]
    if labels["local"] in (labels["request"], labels["failed"]):
        problems.append(msg("pipeline_fallback_label_clash"))

    try:
        with open(os.path.join(ROOT, review_prompt("local")), encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return
    if RELATIVE_LINK.search(text):
        problems.append(msg("pipeline_prompt_relative_link", review_prompt("local")))
    for token in ("${LocalBaseRef}", "${LocalReason}", "${LocalContext}"):
        if token not in text:
            problems.append(msg("pipeline_fallback_token_missing", token))
    try:
        fill(text, dict.fromkeys(("LocalBaseRef", "LocalReason", "LocalContext", "LocalContextMissing"), ""))
    except ValueError as error:
        problems.append(f"{msg('pipeline_where_fallback_prompt')}: {error}")


def check_installed_manifest(problems: list[str]) -> None:
    try:
        with open(os.path.join(ROOT, LOCK), encoding="utf-8") as handle:
            recorded = json.load(handle).get("manifest")
    except (OSError, ValueError, AttributeError):
        return
    if not recorded:
        return
    found = git("hash-object", "--", ".harness/project/manifest.json", check=False)
    if found and found != recorded:
        problems.append(msg("pipeline_manifest_moved", ".harness/project/manifest.json", LOCK))


def check_gitlab_root(problems: list[str]) -> None:
    paths = module_paths()
    if "forge/gitlab" not in paths:
        return
    try:
        with open(os.path.join(ROOT, ".gitlab-ci.yml"), encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return
    import gitlab_workflow
    events = bool(set(event_readers()) & set(paths))
    kit_file = workflow("check")
    flow = bool(gitlab_workflow.rules(gitlab_workflow.read(ROOT, kit_file) or ""))
    block = HARNESS_BLOCK.search(text)
    kit_keys = {key.strip() for key in ROOT_KEY.findall(block.group(0))} if block else set()
    for key in ROOT_KEY.findall(HARNESS_BLOCK.sub("", text)):
        if events:
            problems.append(msg("pipeline_gitlab_own_key", key))
        elif flow and key.strip() == "workflow":
            problems.append(msg("pipeline_gitlab_own_workflow", kit_file))
        elif key.strip() in kit_keys:
            problems.append(msg("pipeline_gitlab_kit_key", key))
    for item in include_items(text[block.end():] if block else "") if events else []:
        if not GITLAB_OWN_RULE.search(item):
            problems.append(msg("pipeline_gitlab_own_include", item.splitlines()[0].strip()))
    lost = gitlab_workflow.missing_stages(ROOT, kit_file)
    if lost:
        problems.append(msg("pipeline_gitlab_stages", lost[0], ", ".join(lost[1])))
    for path, kit in gitlab_workflow.missing(ROOT, kit_file):
        problems.append(msg("pipeline_gitlab_workflow", path, kit_file, "; ".join(" ".join(rule.split()) for rule in kit)))


def include_items(text: str) -> list[str]:
    items: list[list[str]] = []
    level = None
    for line in text.splitlines():
        if line[:1] not in ("", " ", "\t", "#", "-"):
            break
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        found = LIST_ITEM.match(line)
        if found and (level is None or len(found.group(1)) <= level):
            level = len(found.group(1))
            items.append([line])
        elif items:
            items[-1].append(line)
    return ["\n".join(item) for item in items]


def check_docs_free_of_markers(problems: list[str]) -> None:
    markers = [(marker(entry["id"]), entry["id"]) for entry in passes()]
    targets = {methodology("review")["doc"]}
    targets.update(entry["prompt"] for entry in passes())
    targets.update(process["doc"] for process in processes().values())

    for target in sorted(targets):
        try:
            with open(os.path.join(ROOT, target), encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            continue
        for word, name in markers:
            if f"{word}." in text:
                problems.append(msg("pipeline_doc_marker_copy", target, name))


def check_fact_copies(problems: list[str]) -> None:
    numbers = number_words()
    contexts = fact_contexts()
    numbered = re.compile(platform_messages.msg("pipeline_step_number"), re.I)
    compiled: dict[tuple[str, object], re.Pattern[str] | None] = {}
    marks = frozenset(mark.lower() for mark in platform_messages.msg("pipeline_step_marks").split(";"))
    try:
        methodology = manifest_methodology()
        facts = process_facts(methodology)
        project = manifest_project()
        catalog = manifest_catalog()
    except (OSError, ValueError, KeyError) as error:
        problems.append(msg("pipeline_contract_document", ROOT, error))
        return
    checks = []
    for field, value in facts:
        if (field, value) not in compiled:
            compiled[field, value] = fact_pattern(field, value, numbers, contexts)
        if compiled[field, value] is None:
            problems.append(platform_messages.msg("pipeline_fact_no_context", field))
        else:
            checks.append((field, anchors(value, numbers), compiled[field, value]))
    words = sorted(marks.union(*(found for _, found, _ in checks)), key=len, reverse=True)
    scan = Scan(re.compile("|".join(map(re.escape, words))), marks, numbered, checks,
                {step["id"] for process in methodology["processes"].values() for step in process["steps"]})
    patterns = [pattern for record in rule_records(methodology, project, catalog) if "off" not in record
                for pattern in record.get("copies", [])]
    for path in sorted({path for pattern in patterns for path in glob.glob(os.path.join(ROOT, pattern))}):
        with open(path, "rb") as handle:
            data = handle.read()
        relative = os.path.relpath(path, ROOT)
        for number, field in scan.file(path, data.decode("utf-8")):
            problems.append(platform_messages.msg("pipeline_fact_copy", relative, number, field) if field
                            else platform_messages.msg("pipeline_step_number_copy", relative, number))


@dataclasses.dataclass(frozen=True)
class Scan:
    anchor: re.Pattern[str]
    marks: frozenset[str]
    numbered: re.Pattern[str]
    checks: list[tuple[str, tuple[str, ...], re.Pattern[str]]]
    identities: set[str]

    def line(self, line: str) -> list[str]:
        heading = STEP_HEADING.fullmatch(line)
        if heading and heading[1] in self.identities:
            return []
        values = FIELD_REFERENCE.sub("", line)
        hits = set(self.anchor.findall(values.lower()))
        if not hits:
            return []
        found = [""] if hits & self.marks and self.numbered.search(values) else []
        return found + [field for field, words, expression in self.checks
                        if hits.intersection(words) and expression.search(values)]

    def file(self, path: str, text: str) -> list[tuple[int, str]]:
        lines = text.splitlines()
        if not path.endswith(".py"):
            return [(number, field) for number, line in enumerate(lines, 1) for field in self.line(line)]
        try:
            literals = Literals.of(text)
        except SyntaxError:
            return [(number, field) for number, line in enumerate(lines, 1) for field in self.line(line)]
        found = [(node, fields) for node in literals if (fields := dict.fromkeys(self.line(" ".join(node.value.splitlines()))))]
        if not found:
            return []
        marked = sorted({number for number, line in enumerate(lines, 1) if self.line(line)})
        return sorted((next((number for number in marked if node.lineno <= number <= (node.end_lineno or node.lineno)),
                             node.lineno), field) for node, fields in found for field in fields)


class Literals(ast.NodeVisitor):
    def __init__(self) -> None:
        self.found: list[ast.Constant] = []

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            self.found.append(node)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        text = "".join(part.value if isinstance(part, ast.Constant) else "{}" for part in node.values)
        self.found.append(ast.Constant(value=text, lineno=node.lineno, end_lineno=node.end_lineno))
        for part in node.values:
            if isinstance(part, ast.FormattedValue):
                self.visit(part)

    @classmethod
    def of(cls, text: str) -> list[ast.Constant]:
        visitor = cls()
        visitor.visit(ast.parse(text))
        return visitor.found


def process_facts(methodology: dict) -> list[tuple[str, object]]:
    review = methodology["review"]
    facts = [("review.labels." + key, label) for key, label in review["labels"].items()]
    facts += [("review.limits.stallRounds", review["limits"]["stallRounds"])]
    facts += [(f"review.passes[{entry['id']}].budget", entry["budget"]) for entry in review["passes"]]
    for name, process in methodology["processes"].items():
        for step in process["steps"]:
            where = f"processes.{name}.steps[{step['id']}]"
            if "method" in step:
                facts.append((where + ".method", step["method"]))
            if "handoff" in step:
                facts.append((where + ".handoff.label", step["handoff"]["label"]))
            facts += [(where + ".readiness", platform_messages.msg(title_key("readiness", item["id"])))
                      for item in step.get("readiness", [])]
            facts += [(f"{where}.transitions.{state}.limit", transition["limit"])
                      for state, transition in step.get("transitions", {}).items()]
    facts += [("review.fallback." + key, value) for key, value in review["fallback"].items() if type(value) is int]
    return [(field, value) for field, value in facts if value or value == 0]


def anchors(value, numbers: list[str]) -> tuple[str, ...]:
    if type(value) is not int:
        return (str(value).lower(),)
    spelled = re.split(r"[|() ?:\[\]+]+", numbers[value]) if 0 <= value < len(numbers) else []
    return tuple({str(value), *(word.lower() for word in spelled if word)})


def leaf(field: str) -> str:
    return re.sub(r".*\.", "", field)


def number_words() -> list[str]:
    units = platform_messages.msg("pipeline_count_words").split(";")
    teens = platform_messages.msg("pipeline_count_teens").split(";")
    tens = platform_messages.msg("pipeline_count_tens").split(";")
    spelled = units + teens
    for ten in tens:
        spelled += [ten] + [f"(?:{ten})[ ]+(?:{unit})" for unit in units[1:10]]
    return spelled


def fact_contexts() -> dict[str, str]:
    # Ключи литералами: сверка реестра текста видит ключ только в литерале вызова msg.
    return {"method": platform_messages.msg("pipeline_fact_method"),
            "budget": platform_messages.msg("pipeline_fact_budget"),
            "stallRounds": platform_messages.msg("pipeline_fact_stallrounds"),
            "retries": platform_messages.msg("pipeline_fact_retries"),
            "waitMinutes": platform_messages.msg("pipeline_fact_waitminutes"),
            "pollMinutes": platform_messages.msg("pipeline_fact_pollminutes"),
            "timeoutMinutes": platform_messages.msg("pipeline_fact_timeoutminutes"),
            "limit": platform_messages.msg("pipeline_fact_limit")}


def fact_pattern(field: str, value, numbers: list[str], contexts: dict[str, str]) -> re.Pattern[str] | None:
    context = contexts.get(leaf(field), "")
    owner = re.findall(r"\[([^\]]+)\]", field)
    context = context.replace("{id}", re.escape(owner[-1]) if owner else "(?!)")
    if type(value) is int:
        if not context:
            return None
        spelled = re.escape(str(value)) + ("|" + numbers[value] if 0 <= value < len(numbers) else "")
        return re.compile(context.replace("{value}", "(?:" + spelled + ")"), re.I)
    if context:
        return re.compile(context.replace("{value}", re.escape(value)), re.I)
    return re.compile(r"(?<![\w/-])" + re.escape(value) + r"(?![\w/-]|\.[A-Za-z])")


WORKFLOW_LABEL = re.compile(r"label\.name[ \t]*==[ \t]*'([^']*)'")
WORKFLOW_TITLE = re.compile(r"display_title[ \t]*,[ \t]*'([^']*)'")
CODEX_MERGE_KEY = "git-pull-request-merge-method"
CODEX_MERGE = re.compile(r"^[ \t]*git-pull-request-merge-method[ \t]*=[ \t]*[\"']([^\"']*)[\"']", re.M)


def codex_merge_methods(text: str) -> list[str]:
    try:
        pending = [tomllib.loads(text)]
    except tomllib.TOMLDecodeError:
        return CODEX_MERGE.findall(text)
    found = []
    while pending:
        for key, value in pending.pop().items():
            if isinstance(value, dict):
                pending.append(value)
            elif key == CODEX_MERGE_KEY and isinstance(value, str):
                found.append(value)
    return found


def check_tool_copies(problems: list[str]) -> None:
    labels = forge.declared_labels()
    label = methodology("review")["labels"]["request"]
    review = workflow(methodology("review")["workflow"])
    for path in workflow_files():
        relative = os.path.relpath(path, ROOT).replace(os.sep, "/")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        literals = [(found, labels) for found in WORKFLOW_LABEL.finditer(text)] if relative == review else []
        literals += [(found, {label}) for found in WORKFLOW_TITLE.finditer(text)]
        for found, allowed in literals:
            if found.group(1) not in allowed:
                problems.append(msg("pipeline_workflow_label_literal", relative, text.count("\n", 0, found.start()) + 1,
                                    found.group(1), ", ".join(sorted(allowed)) or "-"))
    method = next((step["method"] for process in processes().values() for step in process["steps"]
                   if "merged" in step.get("done", []) and step.get("method")), "")
    path = os.path.join(ROOT, ".codex", "config.toml")
    if method and os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            for found in codex_merge_methods(handle.read()):
                if found != method:
                    problems.append(msg("pipeline_codex_merge_method", found, method))


def load_methodology() -> dict | None:
    try:
        with open(harness_file(METHODOLOGY), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def check_contract(problems: list[str]) -> None:
    methodology = load_methodology()
    if not isinstance(methodology, dict):
        problems.append(msg("pipeline_contract_document", METHODOLOGY, harness_file(METHODOLOGY)))
        return
    check_references(methodology, problems)
    problems += [f"project/manifest.json: {line}" for line in manifest_problems()]


def check_references(methodology: dict, problems: list[str]) -> None:
    known = methodology["runners"]
    for name, runner in known.items():
        if "effort" in runner and runner["effort"] not in EFFORTS:
            problems.append(msg("pipeline_runner_effort", name, runner["effort"], ", ".join(sorted(EFFORTS))))
    declared = methodology["processes"]
    referenced = [("runner", methodology["runner"]), ("auditRunner", methodology["auditRunner"])]
    referenced += [(f"review.passes[{entry['id']}].runner", entry["runner"]) for entry in methodology["review"]["passes"]]
    for where, name in referenced:
        if name not in known:
            problems.append(msg("pipeline_contract_runner", where, "runner", name))
        elif "effort" not in known[name]:
            problems.append(msg("pipeline_runner_no_effort", where, name))
    if methodology["review"]["fallback"]["runner"] not in known:
        problems.append(msg("pipeline_contract_runner", "review.fallback.runner", "runner",
                            methodology["review"]["fallback"]["runner"]))
    rules = {rule["id"]: rule for rule in methodology["rules"]}
    for name, process in declared.items():
        for step in process["steps"]:
            stage = f"processes.{name}.{step['id']}"
            for gate in step.get("gates", []):
                if not rules.get(gate, {}).get("gate"):
                    problems.append(msg("pipeline_step_gate", stage, gate))
            if "merged" in step.get("done", []) and step["executor"] == "human" and "method" not in step:
                problems.append(platform_messages.msg("pipeline_step_method", stage + ".method", "-", "squash, merge, rebase"))
            if step.get("handoff", {}).get("actor") == step["executor"]:
                problems.append(msg("pipeline_handoff_same_actor", msg("pipeline_where_handoff_step", step["id"]),
                                    repr(step["executor"])))
            for flag in ("base", "since"):
                if step.get(flag) and not step.get("command"):
                    problems.append(msg("pipeline_contract_field", f"{stage}.command"))
    check_processes(methodology, problems)
    ids = [entry["id"] for entry in methodology["review"]["passes"]]
    if set(methodology["tokens"]["passMarkers"]) != set(ids):
        problems.append(msg("pipeline_pass_markers", ", ".join(sorted(methodology["tokens"]["passMarkers"])), ", ".join(ids)))
    words = list(methodology["tokens"]["verdicts"].values())
    if words[0] == words[1]:
        problems.append(msg("pipeline_verdict_words", repr(words)))
    check_titles(methodology, problems)


def reachable(methodology: dict) -> tuple[dict[str, str], list[str], dict[str, str]]:
    pipelines, processes_found = methodology["pipelines"], methodology["processes"]
    places: dict[str, str] = {}
    roots: dict[str, str] = {}
    broken: list[str] = []
    pending = [(entry["pipeline"], entry["workspace"], f"entries.{name}", entry["pipeline"])
               for name, entry in methodology["entries"].items()]
    while pending:
        pipeline, place, where, root = pending.pop(0)
        if pipeline not in pipelines:
            broken.append(msg("pipeline_unknown", where, pipeline))
            continue
        if pipeline in places:
            continue
        places[pipeline], roots[pipeline] = place, root
        for process in pipelines[pipeline]:
            for step in processes_found.get(process, {}).get("steps", []):
                for label, value in step.get("prompts", {}).items():
                    detour = value.get("detour")
                    if detour:
                        pending.append((detour["pipeline"], place, f"processes.{process}.{step['id']}.prompts.{label}",
                                        root))
    return places, broken, roots


def check_processes(methodology: dict, problems: list[str]) -> None:
    import pipeline_next

    declared = step_docs(methodology["processes"])
    places, broken, roots = reachable(methodology)
    problems += broken
    problems += [msg("pipeline_unreachable", "pipelines." + name) for name in methodology["pipelines"] if name not in places]
    used = {process for name in places for process in methodology["pipelines"][name]}
    problems += [msg("pipeline_unreachable", "processes." + name) for name in declared if name not in used]
    facts = pipeline_facts.registry()
    actions = pipeline_facts.actions()
    produced: set[str] = set()
    session = {name: engine.session_spec(name, value) for name, value in methodology["session"].items()}
    referenced = {path for spec in session.values() for path in spec["prompts"]}
    for pipeline, place in places.items():
        try:
            stages = engine.stage_list(methodology["pipelines"][pipeline], declared)
        except Blocked as error:
            problems.append(f"pipelines.{pipeline}: {error}")
            continue
        kind = pipeline_next.SESSIONS[place]
        root = [step for name in methodology["pipelines"][roots[pipeline]] for step in declared.get(name, {}).get("steps", [])]
        supplied = set(facts_release.RELEASE_VALUES) if pipeline_facts.produced(root, "release-pr") else set()
        keys = {stage["id"] for stage in stages}
        for stage in stages:
            for step in stage["definition"]["steps"]:
                for state, transition in step.get("transitions", {}).items():
                    if transition["target"] not in keys:
                        problems.append(msg("pipeline_contract_transition", f"pipelines.{pipeline}.{stage['id']}", state))
        steps = [step for stage in stages for step in stage["definition"]["steps"]]
        have: set[str] = set()
        for stage in stages:
            for step in stage["definition"]["steps"]:
                where = f"pipelines.{pipeline}: processes.{stage['process']}.{step['id']}"
                for need in step.get("needs", []):
                    if need not in have:
                        problems.append(msg("pipeline_need_unreached", where, need))
                for fact in step.get("done", []):
                    produced.add(fact)
                    if fact not in facts:
                        problems.append(msg("pipeline_fact_unknown", where, fact))
                have.update(step.get("done", []))
                offered = engine.offered(step, steps)
                prompts = step.get("prompts", {})
                for label in sorted(set(prompts) - set(offered)):
                    problems.append(msg("pipeline_variant_unused", where, label))
                for label, values in offered.items():
                    spec = engine.variant(step, label, methodology["session"])
                    referenced.update(spec["prompts"])
                    check_variant(spec, set(kind.VALUES) | supplied | set(values), f"{where}.prompts.{label}", actions,
                                  problems)
    problems += [msg("pipeline_fact_unproduced", fact) for fact in sorted(set(facts) - produced)]
    check_actions(facts, actions, problems)
    for name, values in (("report", ("SessionId", "GateCommand", "PipelineState")),
                         ("delegate", ("SessionId", "GateCommand", "DelegateDoc")), ("wrong-copy", ("WorkTree",))):
        check_variant(session[name], set(values), f"session.{name}", actions, problems)
    check_entries(methodology, problems)
    check_prompt_files(referenced | {step["doc"] for process in declared.values() for step in process["steps"]}, problems)


def check_actions(facts: dict, actions: dict, problems: list[str]) -> None:
    for named, fact in facts.items():
        for field in ("then", "after"):
            name = getattr(fact, field)
            if name and not getattr(actions.get(name), "apply", None):
                problems.append(msg("pipeline_fact_action", named, field, name))
        if fact.action and not getattr(actions.get(fact.action), "run", None):
            problems.append(msg("pipeline_fact_action", named, "action", fact.action))
    owners: dict[str, str] = {}
    for named, action in actions.items():
        for flag, _ in action.flags:
            if owners.setdefault(flag, named) != named or flag in ENGINE_FLAGS:
                problems.append(msg("pipeline_action_flag", flag, named, owners[flag]))


def check_variant(spec: dict, values: set[str], where: str, actions: dict, problems: list[str]) -> None:
    for path in spec["prompts"]:
        try:
            with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            problems.append(msg("pipeline_path_missing", where, path))
            continue
        for name in sorted(set(text_templates.names(text)) - values):
            problems.append(msg("pipeline_variant_value", where, path, name))
    action = spec.get("action") or spec.get("run")
    if action and action not in actions:
        problems.append(msg("pipeline_variant_action", where, action))


def check_entries(methodology: dict, problems: list[str]) -> None:
    defaults = [name for name, entry in methodology["entries"].items() if entry.get("default")]
    if len(defaults) != 1 or methodology["entries"][defaults[0]]["kind"] != "skill":
        problems.append(msg("pipeline_entry_default", ", ".join(defaults) or "-"))
    agents = [name for name, entry in methodology["entries"].items() if entry["kind"] == "agent"]
    if len(agents) != 1:
        problems.append(msg("pipeline_entry_agent", ", ".join(agents) or "-"))
    skills: dict[str, str] = {}
    for name, entry in methodology["entries"].items():
        if entry["kind"] == "skill" and skills.setdefault(entry["pipeline"], name) != name:
            problems.append(msg("pipeline_entry_twice", f"entries.{name}", entry["pipeline"], skills[entry["pipeline"]]))
    for name, entry in methodology["entries"].items():
        pipeline = methodology["pipelines"].get(entry["pipeline"])
        if pipeline is None:
            continue
        stops = engine.stop_ids(engine.stage_list(pipeline, methodology["processes"]))
        for stop in entry.get("until", []):
            if stop not in stops:
                problems.append(msg("pipeline_entry_stop", f"entries.{name}.until", stop))
        if entry.get("delegate"):
            check_target(entry["delegate"], f"entries.{name}.delegate", problems)
        if entry["kind"] == "agent":
            try:
                engine.audit_processes(pipeline, methodology["processes"], {rule["id"]: rule for rule in methodology["rules"]})
            except Blocked as error:
                problems.append(f"entries.{name}: {error}")


def catalog_texts(node) -> list[str]:
    if isinstance(node, dict):
        return [text for value in node.values() for text in catalog_texts(value)]
    if isinstance(node, list):
        return [text for value in node for text in catalog_texts(value)]
    return [node] if isinstance(node, str) else []


def code_prompts(folder: str) -> set[str]:
    found = set()
    for path in glob.glob(os.path.join(ROOT, KIT_CODE, "**", "*.py"), recursive=True):
        with open(path, encoding="utf-8") as handle:
            found |= {os.path.join(folder, name + ".md") for name in PROMPT_NAME.findall(handle.read())}
    return found


def check_prompt_files(referenced: set[str], problems: list[str]) -> None:
    folder = os.path.normpath(os.path.join(ROOT, text_templates.PROMPTS))
    found = sorted(glob.glob(os.path.join(folder, "**", "*.md"), recursive=True))
    sources = {*referenced, *round_paths(), *(entry["prompt"] for entry in agent_prompts()),
               *(text for text in catalog_texts(manifest_catalog()) if text.endswith(".md"))}
    named = {os.path.normpath(os.path.join(ROOT, path.partition("#")[0])) for path in sources} | code_prompts(folder)
    pending = [path for path in named if path.startswith(folder) and os.path.isfile(path)]
    while pending:
        current = pending.pop()
        with open(current, encoding="utf-8") as handle:
            for link in PROMPT_LINK.findall(handle.read()):
                target = os.path.normpath(os.path.join(os.path.dirname(current), link))
                if target.startswith(folder) and target not in named and os.path.isfile(target):
                    named.add(target)
                    pending.append(target)
    for path in found:
        if os.path.normpath(path) not in named:
            problems.append(msg("prompt_uncalled", os.path.relpath(path, ROOT).replace(os.sep, "/")))


def titled(methodology: dict) -> list[str]:
    keys = [title_key("readiness", item["id"]) for process in methodology["processes"].values()
            for step in process["steps"] for item in step.get("readiness", [])]
    keys += [title_key("pass", entry["id"]) for entry in methodology["review"]["passes"]]
    keys += [title_key("issue_type", name) for name in methodology["policies"]["issues"]["types"]]
    keys += [title_key("priority", name) for name in methodology["policies"]["issues"]["priorities"]]
    return list(dict.fromkeys(keys))


def check_titles(methodology: dict, problems: list[str]) -> None:
    wanted = titled(methodology)
    known = platform_messages.TEMPLATES
    problems += [msg("pipeline_title_missing", key, platform_messages.REGISTRY) for key in wanted if key not in known]
    kit = load_messages(platform_messages.REGISTRY)
    problems += [msg("pipeline_title_unused", key, platform_messages.REGISTRY)
                 for key in sorted(kit) if key.startswith("title_") and key not in wanted]


def workflow_jobs(text: str) -> dict[str, str]:
    jobs: dict[str, str] = {}
    lines = text.splitlines()
    inside = False
    name, start = "", 0
    for index, line in enumerate(lines):
        if not inside:
            inside = line.rstrip() == "jobs:"
            continue
        if line[:1] not in ("", " ", "#"):
            break
        found = JOB_LINE.match(line)
        if not found:
            continue
        if name:
            jobs[name] = "\n".join(lines[start:index])
        name, start = found.group(1), index
    if name:
        jobs[name] = "\n".join(lines[start:])
    return jobs


def gitlab_blocks(text: str) -> dict[str, str]:
    blocks: dict[str, str] = {}
    lines = text.splitlines()
    name, start = "", 0
    for index, line in enumerate(lines):
        if line[:1] in ("", " ", "\t", "#"):
            continue
        if name:
            blocks[name] = "\n".join(lines[start:index])
        found = GITLAB_JOB_LINE.match(line)
        name = found.group(1) if found else ""
        start = index
    if name:
        blocks[name] = "\n".join(lines[start:])
    return blocks


def gitlab_jobs(text: str) -> dict[str, str]:
    return {name: body for name, body in gitlab_blocks(text).items() if name not in GITLAB_KEYS}


def ci_jobs(relative: str) -> dict[str, str]:
    # По отступу, без PyYAML: библиотеки нет на каждом раннере.
    try:
        with open(os.path.join(ROOT, relative), encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return {}
    return workflow_jobs(text) if relative.startswith(".github/") else gitlab_jobs(text)


def guard_needs(guard: str) -> set[str]:
    found = re.search(r"^([ \t]+)needs:[ \t]*(.*)$", guard, re.M)
    if not found:
        return set()
    inline = re.sub(r"(?:^|\s+)#.*$", "", found.group(2)).strip()
    if inline:
        return {name.strip().strip("'\"") for name in inline.strip("[]").split(",") if name.strip()}
    indent = len(found.group(1))
    names: set[str] = set()
    for line in guard[found.end():].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        depth = len(line) - len(line.lstrip())
        item = re.match(r"[ \t]*-[ \t]*(?:job:[ \t]*)?['\"]?([^'\"\s]+)", line)
        if item and depth >= indent:
            names.add(item.group(1))
        elif depth <= indent:
            break
    return names


def round_jobs(jobs: dict[str, str]) -> dict[str, list[tuple[str, str]]]:
    return {job: ROUND_CALL.findall(body) for job, body in jobs.items()}


def calling(calls: dict[str, list[tuple[str, str]]], command: str) -> str:
    return next((job for job, found in calls.items() if any(call[0] == command for call in found)), "")


def check_kinds(problems: list[str]) -> None:
    from agent_runtime import COMMANDS, OUTCOMES
    from session_log import READERS
    for part, table in (("agent_runtime.COMMANDS", COMMANDS), ("agent_runtime.OUTCOMES", OUTCOMES),
                        ("session_log.READERS", READERS)):
        for kind in RUNNER_KINDS:
            if kind not in table:
                problems.append(msg("pipeline_runner_adapter_missing", kind, part))
        for kind in sorted(set(table) - set(RUNNER_KINDS)):
            problems.append(msg("pipeline_runner_adapter_extra", kind, part))
    from pipeline_readiness import Readiness
    coded = sorted(Readiness(None).ready_readers())
    if coded != sorted(engine.readers()):
        problems.append(msg("pipeline_readers_diverged", ", ".join(coded), ", ".join(sorted(engine.readers()))))


def check_trusted(relative: str, text: str, jobs: dict[str, str], gitlab: bool, problems: list[str]) -> None:
    for ref in HEAD_REFS:
        if ref in text:
            problems.append(msg("pipeline_head_ref", relative, ref))
    for job, body in jobs.items():
        if gitlab:
            if not GITLAB_GATE.search(body):
                problems.append(msg("pipeline_gitlab_rules", relative, job))
            continue
        if not re.search(r"^[ \t]+steps:", body, re.M):
            continue
        checkouts = len(CHECKOUT.findall(body))
        if not checkouts or checkouts != len(BASE_REF.findall(body)) or checkouts != len(NO_CREDENTIALS.findall(body)):
            problems.append(msg("pipeline_checkout_not_base", relative, job,
                                "${{ github.event.pull_request.base.sha }}"))
    if not gitlab:
        check_github_boundary(relative, text, jobs, problems)
    check_pipeline_runtime(relative, jobs, problems)


def permissions_readonly(text: str, *, required: bool = False) -> bool:
    found = re.search(r"^([ \t]*)permissions:[ \t]*([^\n]*)", text, re.M)
    if not found:
        return not required
    inline = found.group(2).partition("#")[0].strip()
    if inline:
        return inline in ("read-all", "{}")
    indent = len(found.group(1))
    entries = 0
    for line in text[found.end():].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if len(line) - len(line.lstrip()) <= indent:
            break
        if not re.fullmatch(r"\s+[a-z-]+:[ \t]*(?:read|none)[ \t]*(?:#.*)?", line):
            return False
        entries += 1
    return entries > 0


def check_github_boundary(relative: str, text: str, jobs: dict[str, str], problems: list[str]) -> None:
    root = gitlab_blocks(text)
    events = root.get("on", "")
    allowed_events = {"pull_request_target", "issue_comment", "workflow_run"}
    declared_events = set(re.findall(r"^  ([a-z_]+):", events, re.M))
    if "pull_request_target" not in declared_events or declared_events - allowed_events:
        problems.append(msg("pipeline_boundary_trigger", relative))
    if not permissions_readonly(root.get("permissions", ""), required=True):
        problems.append(msg("pipeline_boundary_permissions", relative, "permissions"))
    calls = round_jobs(jobs)
    guard = calling(calls, "guard")
    if guard and not re.search(r"^[ \t]+REVIEW_TRUSTED_PUBLISHER:[ \t]*['\"]?true['\"]?[ \t]*$", jobs[guard], re.M):
        problems.append(msg("pipeline_boundary_publisher", relative, guard))
    for job, body in jobs.items():
        commands = PIPELINE_CALL.findall(body)
        is_audit = any(command == "audit" for command, _ in commands)
        is_pass = any(command == "pass" for command, _ in calls[job])
        if (is_pass or is_audit) and not permissions_readonly(body):
            problems.append(msg("pipeline_boundary_permissions", relative, job))
        steps = re.search(r"^[ \t]+steps:[ \t]*\n", body, re.M)
        if not steps:
            continue
        for step in include_items(body[steps.end():]):
            if (re.search(r"uses:[ \t]*actions/download-artifact@", step)
                    and re.search(r"^[ \t]+(?:repository|run-id|github-token):", step, re.M)):
                problems.append(msg("pipeline_boundary_artifacts", relative, job))


def check_pipeline_runtime(relative: str, jobs: dict[str, str], problems: list[str]) -> None:
    commands = [call for body in jobs.values() for call in PIPELINE_CALL.findall(body)]
    audit = any(command == "audit" for command, _ in commands)
    ready = any(command == "check-ready" and re.search(r"--publish-context[= \t]+" + re.escape(READY_STATUS) + r"\b", args)
                for command, args in commands)
    for command, present in (("audit", audit), ("check-ready --publish-context " + READY_STATUS, ready)):
        if not present:
            problems.append(msg("pipeline_boundary_runtime", relative, command))


def resource_group(body: str) -> str:
    found = RESOURCE_GROUP.search(body)
    return found.group(1) if found else ""


def check_deferred(relative: str, jobs: dict[str, str], calls: dict[str, list[tuple[str, str]]], prepare: str,
                   guard: str, problems: list[str]) -> None:
    sessions = {job for job, found in calls.items() if any(command == "pass" for command, _ in found)}
    deferred = {job for job in sessions if DEFER.search(jobs[job])}
    collecting = bool(guard) and COLLECT.search(jobs[guard]) is not None
    if deferred and deferred != sessions:
        problems.append(msg("pipeline_defer_mixed", relative, ", ".join(sorted(sessions - deferred))))
    if deferred and guard and not collecting:
        problems.append(msg("pipeline_defer_guard", relative, guard))
    if collecting and not deferred:
        problems.append(msg("pipeline_defer_unused", relative, guard))
    if not deferred or relative.startswith(".github/"):
        return
    for job in (prepare, guard):
        if job and resource_group(jobs[job]) != PUBLISH_GROUP:
            problems.append(msg("pipeline_publish_group", relative, job, PUBLISH_GROUP))


def check_workflow(problems: list[str]) -> None:
    relative = workflow(methodology("review")["workflow"])
    path = os.path.join(ROOT, relative)
    if not relative or not os.path.exists(path):
        return

    with open(path, encoding="utf-8") as handle:
        text = handle.read()

    gitlab = not relative.startswith(".github/")
    if gitlab and not KEEP_ON_COMMIT.search(gitlab_blocks(text).get("workflow", "")):
        problems.append(msg("pipeline_round_auto_cancel", relative))
    jobs = ci_jobs(relative)
    if not jobs:
        problems.append(msg("pipeline_workflow_no_jobs", relative))
        return

    calls = round_jobs(jobs)
    prepare, guard = calling(calls, "prepare"), calling(calls, "guard")
    for command, job in (("prepare", prepare), ("guard", guard)):
        if not job:
            problems.append(msg("pipeline_round_job_missing", relative, command))
    waited = guard_needs(jobs.get(guard, ""))
    named = PREPARE_JOB.search(jobs.get(guard, ""))
    if guard and prepare and (not named or named.group(1) != prepare):
        problems.append(msg("pipeline_guard_prepare_name", guard, named.group(1) if named else "-", prepare))
    if guard and prepare and prepare not in waited:
        problems.append(msg("pipeline_guard_no_prepare", guard, prepare))

    declared = {entry["id"] for entry in passes()}
    for job, found in calls.items():
        for command, name in found:
            if command == "pass" and name not in declared:
                problems.append(msg("pipeline_pass_unknown", relative, job, name))
    check_deferred(relative, jobs, calls, prepare, guard, problems)

    for entry in passes():
        name, word = entry["id"], marker(entry["id"])
        job = entry["job"]
        if job not in jobs:
            problems.append(msg("pipeline_pass_no_job", name, job))
        elif ("pass", name) not in calls[job]:
            problems.append(msg("pipeline_pass_not_called", name, job, name))
        if not gitlab and prepare and not re.search(rf"^\s+run_{re.escape(name)}:", jobs[prepare], re.M):
            problems.append(msg("pipeline_prepare_no_run", name, prepare, name))
        if job and guard and job not in waited:
            problems.append(msg("pipeline_guard_not_waiting", name, guard, job))
        if word in text:
            problems.append(msg("pipeline_workflow_marker_copy", name))

    if prepare:
        expected_outputs = {"run_audit", *(f"run_{entry['id']}" for entry in passes())}
        for extra in sorted(set(re.findall(r"^\s+(run_[a-z0-9_-]+):", jobs[prepare], re.M)) - expected_outputs):
            problems.append(msg("pipeline_prepare_extra_output", prepare, extra))
    for extra in sorted(waited - {prepare} - {entry["job"] for entry in passes()}):
        problems.append(msg("pipeline_guard_extra_job", guard, extra))
    for extra in sorted(set(re.findall(r"^\s+((?:RUN|RESULT)_[A-Z0-9_]+):", jobs.get(guard, ""), re.M))):
        problems.append(msg("pipeline_guard_env_pass", guard, extra, prepare))

    label = methodology("review")["labels"]["request"]
    if not gitlab and label not in text:
        problems.append(msg("pipeline_workflow_literal_missing", relative, msg("pipeline_what_label"), label))

    check_trusted(relative, text, jobs, gitlab, problems)
    if gitlab:
        folder = os.path.join(ROOT, ".gitlab", "ci")
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            parent = f".gitlab/ci/{name}"
            if parent == relative or not name.endswith(".yml"):
                continue
            for job, body in ci_jobs(parent).items():
                if f"local: {relative}" in body and not GITLAB_GATE.search(body):
                    problems.append(msg("pipeline_gitlab_rules", parent, job))


def check_review(problems: list[str]) -> None:
    for entry in passes():
        where = msg("pipeline_where_pass", entry["id"])
        for item in sorted(entry.get("prose", {}).get("except", [])):
            if not any(path == item or path.startswith(item.rstrip("/") + "/") for path in absent()) \
                    and not os.path.exists(os.path.join(ROOT, item)):
                problems.append(msg("pipeline_prose_except_missing", where, item))
        opened = [tool for tool in tools(entry["runner"])["allow"] if OPEN_TOOLS.match(tool)]
        if opened:
            problems.append(msg("pipeline_review_tools_forge", entry["runner"], ", ".join(opened)))

    stall = methodology("review")["limits"]["stallRounds"]
    budgets = [entry["budget"] for entry in passes()]
    if stall <= max(budgets):
        problems.append(msg("pipeline_stall_low", stall, max(budgets)))


def diverged(problems: list[str]) -> int:
    print(msg("pipeline_diverged"), file=sys.stderr)
    for line in problems:
        print(f"  x {line}", file=sys.stderr)
    return 1


def check_prompts(problems: list[str]) -> None:
    for kind, spec in KINDS.items():
        check_target(spec["commonPrompt"], msg("pipeline_where_agent_prompt", kind), problems)
    for item in agent_prompts():
        check_target(item["prompt"], msg("pipeline_where_agent_prompt", item["id"]), problems)
        for key in ("allow", "deny"):
            if not tools(item["id"])[key]:
                problems.append(msg("pipeline_agent_tools_unset", item["id"], key))
    found = phrases()
    for name, text in found.items():
        try:
            fill(text, {"ChangeRef": ""})
        except ValueError as error:
            problems.append(f"{name}: {error}")
    for name in REQUIRED_PHRASES:
        if not found.get(name):
            problems.append(msg("pipeline_phrase_missing", name, PHRASES))
