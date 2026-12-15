from __future__ import annotations

from session_results import native_result, session_result
import review_evidence
import process_config
import session_cost
import session_log
from agent_hook import agent
import text_templates
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from ci_common import ROOT, bash, agent_run_command, change_env, file_hash, forge, GitError, git, git_run, tracker, msg, log_tail, workflow
from manifest import methodology
import pipeline_engine as engine
import facts_review
import pipeline_facts
from pipeline_state import Blocked, SourceTree, Journal, digest
from pipeline_readiness import Readiness


class Pipeline:

    def __init__(self, args: argparse.Namespace, worktree: str):
        self.runtime = SourceTree(worktree)
        self.readiness = Readiness(self)
        self.args = args
        self.composition = methodology('pipelines').get(args.pipeline)
        self.processes = process_config.processes()
        self.steps = engine.stages(args.pipeline)
        if args.command in ('audit', 'check-ready', 'ready') and not self.judged_steps():
            raise Blocked(msg('runtime_stage_needs_an_external_executor') + args.pipeline)
        if args.command in ('audit', 'check-ready', 'ready'):
            self.audit_processes = engine.audit_processes(self.composition, self.processes)
        if not args.until:
            stops = engine.entry_of(args.pipeline).get('until', [])
            if not stops:
                raise Blocked(msg('runtime_explicit_stop_required') + args.pipeline)
            args.until = stops[-1]
        if args.until not in engine.stop_ids(self.steps):
            raise Blocked(msg('runtime_missing_process_definition') + args.until)
        self.task = Path(args.task).read_text(encoding='utf-8').strip() if args.task else self.task_context()
        if not self.task:
            raise Blocked(msg('runtime_task_context_is_empty'))
        self.context = digest([self.task, args.pipeline, args.issue, args.change, sorted(args.required_check)])
        self.journal = None
        self.answered: dict = {}
        if args.command in ("audit", "check-ready", "ready"):
            if not args.change or (args.command != "ready" and not args.report):
                raise Blocked(msg("runtime_stateless_ci_verification_requires_report_and_change"))
            self.work = Path(args.report).resolve().parent if args.report else Path(tempfile.mkdtemp(prefix="pipeline-ready-"))
            self.work.mkdir(parents=True, exist_ok=True)
            self.state = {"v": 1, "context": self.context, "records": {}, "transitions": {}}
        else:
            self.journal = Journal(self.runtime, self.context)
            self.work = self.journal.directory
            self.state = self.journal.load()
        self.records = self.state["records"]

    def judged_steps(self) -> list[tuple[dict, dict]]:
        return engine.judged(self.steps)

    def task_context(self) -> str:
        if self.args.command not in ('audit', 'check-ready', 'ready') or not self.args.change:
            raise Blocked(msg('runtime_pipeline_execution_requires_task'))
        return review_evidence.task_context(self.args.change)

    def save(self) -> None:
        if self.journal is None:
            raise Blocked(msg("runtime_stateless_ci_verification_requires_report_and_change"))
        self.journal.save(self.state)

    def change(self):
        if not self.args.change:
            known = self.state.get('change', 0)
            candidates = [known] if known else forge.open_changes(git('branch', '--show-current', cwd=self.runtime.path))
            if len(candidates) != 1:
                raise Blocked(msg('runtime_a_unique_pr_or_change_is_required_for_pr_assertions'))
            self.args.change = candidates[0]
            self.state['change'] = candidates[0]
            self.save()
        found = forge.change(self.args.change)
        if found is None or not getattr(found, 'base_sha', ''):
            raise Blocked(msg('runtime_pr_or_its_current_base_sha_is_unavailable'))
        return found

    def snapshot(self) -> dict:
        change = self.change() if self.args.change or self.state.get('change') else None
        base = getattr(change, 'base_sha', '') or forge.branch_head(self.args.base.removeprefix('origin/'))
        if not base or git('rev-parse', '--verify', base, cwd=self.runtime.path, check=False) != base:
            raise Blocked(msg('runtime_current_remote_base_is_unavailable_locally_fetch_it_before_contin'))
        return {'head': git('rev-parse', 'HEAD', cwd=self.runtime.path), 'base': base, 'source': self.runtime.source(), 'policy': review_evidence.policy_hash(base), 'composition': digest(self.composition), 'task': self.context}

    def require_clean(self) -> None:
        if git('status', '--porcelain', cwd=self.runtime.path):
            raise Blocked(msg('runtime_a_committed_clean_source_snapshot_is_required'))

    def related_issue(self, branch: str, change=None) -> str:
        body_refs = review_evidence.body_references(change) if change else {}
        references = review_evidence.task_references(change, body_refs) if change else {}
        named = tracker.branch_issue(branch)
        issue = str(self.args.issue or named or "")
        if not issue and references:
            if len(references) != 1:
                raise Blocked(msg("runtime_ambiguous_task_issue"))
            issue = str(next(iter(references)))
        if named and issue != str(named):
            raise Blocked(msg("runtime_task_and_branch_registration_do_not_match"))
        if change and issue and issue not in body_refs:
            raise Blocked(msg("runtime_pr_does_not_reference_the_task_issue"))
        return issue

    def claim(self, branch: str, change=None, actor: bool = False) -> dict:
        key = self.related_issue(branch, change)
        if not key:
            if not branch or branch in ("HEAD", self.args.base.removeprefix("origin/")):
                raise Blocked(msg("runtime_a_direct_task_requires_its_context_and_a_feature_branch"))
            return {"task": self.context, "branch": branch}
        issue, read = tracker.readable(key)
        if not read:
            return {"task": self.context, "branch": branch}
        if not issue or not issue.open:
            raise Blocked(msg("runtime_task_and_branch_registration_do_not_match"))
        if not getattr(issue, "assignees", ()) or actor and tracker.login() not in issue.assignees:
            raise Blocked(msg("runtime_the_tracker_does_not_confirm_the_current_assignee"))
        named = str(tracker.branch_issue(branch) or "") == key
        if not named and branch not in getattr(tracker.issue_branches(key), "linked", {}):
            raise Blocked(msg("runtime_the_tracker_does_not_confirm_the_linked_branch"))
        return {"issue": issue.key, "branch": branch, "assignees": list(issue.assignees)}

    def external(self, step: dict) -> dict:
        found = {}
        for fact in pipeline_facts.journaled(step):
            if fact.observe:
                found.update(fact.observe(self))
        return found

    def evidence(self, step: dict) -> dict:
        found = {}
        for fact in pipeline_facts.journaled(step):
            if fact.evidence:
                found.update(fact.evidence(self))
        return found

    def based(self, argv: list[str], base: bool) -> list[str]:
        return [*argv, '--base', self.args.base] if base else [*argv]

    def command(self, argv: list[str], key: str) -> dict:
        if not argv or not all((isinstance(item, str) and item for item in argv)):
            raise Blocked(msg('runtime_missing_executable_command') + key)
        path = self.work / (key.replace('/', '-') + '.log')
        env = dict(os.environ)
        if self.args.change:
            change = self.change()
            env.update(change_env(change))
        with path.open('w', encoding='utf-8') as handle:
            result = subprocess.run(argv, cwd=self.runtime.path, env=env, stdout=handle, stderr=subprocess.STDOUT, check=False)
        if result.returncode:
            print(log_tail(path), end="", file=sys.stderr, flush=True)
            raise Blocked(msg('pipeline_run_command_failed', ' '.join(argv), path))
        return {'argv': argv, 'exit': result.returncode, 'log': str(path), 'sha256': file_hash(path)}

    def agent(self, definition: dict, step: dict, key: str, audit: bool) -> dict:
        reference = methodology('auditRunner' if audit else 'runner')
        if not process_config.effort(reference):
            raise Blocked(msg('runtime_missing_agent_runner') + str(reference))
        selected = process_config.runner_for(str(reference), process_config.ci_kind(*(("review",) if audit else ()), "issue"))
        kind = selected['kind']
        owners = definition.get('steps', []) if step.get('processAudit') else []
        paths = list(dict.fromkeys(filter(None, [definition.get('doc', ''), step.get('doc', ''),
                                                 *(item.get('doc', '') for item in owners)])))
        files = dict.fromkeys((path.partition('#')[0] for path in paths), 1)
        docs = [Path(ROOT, path).read_text(encoding='utf-8') if '#' not in path else text_templates.section(path)
                for path in paths if '#' not in path or path.partition('#')[0] not in paths]
        sections = ', '.join(paths)
        before = self.snapshot()
        text = text_templates.prompt('stage/audit' if audit else 'stage/execute', {
            'StageKey': key, 'StageSnapshot': json.dumps(before, sort_keys=True), 'StageTask': self.task,
            'StageSections': sections, 'StageInstructions': '\n\n'.join(docs)})
        if step.get('processAudit'):
            text += '\n' + text_templates.prompt('stage/process-audit', {
                'StageDefinition': json.dumps(definition, sort_keys=True),
                'StageObservations': json.dumps(self.audit_evidence, sort_keys=True, ensure_ascii=False)})
        path = self.work / (key.replace('/', '-') + ('.audit' if audit else '.agent'))
        prompt_file, log = (str(path) + '.prompt.md', str(path) + '.jsonl')
        Path(prompt_file).write_text(text, encoding='utf-8')
        allowed = ','.join(selected['tools']['allow'])
        disallowed = ','.join(selected['tools']['deny'])
        argv = agent_run_command(kind, 'review' if audit else 'agent', selected['model'], selected.get('effort', ''), prompt_file, log, workdir=self.runtime.path, allowed=allowed, disallowed=disallowed, minutes=self.args.timeout_minutes,
                                detached=self.journal is None or engine.entry_of(self.args.pipeline).get("workspace") != "task", purpose='process-audit' if audit else '')
        Path(log).unlink(missing_ok=True)
        try:
            invocation = self.command(argv, key + ('-audit' if audit else '-agent'))
        finally:
            if self.journal is not None and Path(log).is_file():
                spent = session_cost.usage(session_result(log) or {})
                self.state['usage'] = session_cost.total([self.state.get('usage', {}), spent])
                items = session_log.journal(log)
                self.state['documents'] = session_log.merged(self.state.get('documents'), files,
                                                             session_log.reads(agent(kind), items, str(self.runtime.path), skills=True))
                self.state['model'] = session_log.model_of(native_result(items), {}) or selected['model']
                self.save()
        result = session_result(log)
        if not result or result.get('is_error'):
            raise Blocked(msg('runtime_agent_produced_no_successful_result') + key)
        decision = 'completed'
        if audit:
            if self.snapshot() != before:
                raise Blocked(msg('runtime_source_snapshot_changed_during_independent_audit') + key)
            text = result.get('result', '')
            matches = list(re.finditer('^\\s*VERDICT:\\s*(approve|changes|blocked)\\s*$', text, re.I | re.M))
            if len(matches) != 1 or not text[:matches[0].start()].strip():
                raise Blocked(msg('runtime_missing_structured_substantive_audit_verdict') + key)
            decision = matches[0].group(1).lower()
        return {'runner': reference, 'invocation': invocation, 'log': log, 'sha256': file_hash(log), 'decision': decision, 'snapshot': self.snapshot()}

    def valid(self, record: dict, snapshot: dict) -> bool:
        if record.get('outcome') != 'success' or record.get('snapshot') != snapshot:
            return False
        for command in record.get('commands', []):
            if command.get('exit') != 0 or not Path(command.get('log', '')).is_file():
                return False
            if file_hash(command['log']) != command.get('sha256'):
                return False
        audit = record.get('audit')
        if audit:
            invocation = audit.get('invocation', {})
            if audit.get('decision') != 'approve' or audit.get('snapshot') != snapshot or invocation.get('exit') != 0 or (not Path(invocation.get('log', '')).is_file()) or (file_hash(invocation['log']) != invocation.get('sha256')) or (not Path(audit.get('log', '')).is_file()) or (file_hash(audit['log']) != audit.get('sha256')):
                return False
            result = session_result(audit['log'])
            text = result.get('result', '') if result and (not result.get('is_error')) else ''
            if not re.search('(?m)^VERDICT: approve\\s*$', text) or not text.partition('VERDICT:')[0].strip():
                return False
        return bool(record.get('commands') or audit or record.get('external'))

    def observed(self, step: dict) -> bool:
        return any(item['reader'] == engine.CHECKS for item in step.get('readiness', []))

    def once(self, key: str) -> bool:
        stage, name = key.split('/', 1)
        process = next((entry['process'] for entry in self.steps if entry['id'] == stage), '')
        step = next((step for step in self.processes.get(process, {}).get('steps', []) if step['id'] == name), {})
        return any(fact.once for fact in pipeline_facts.facts(step))

    def run_step(self, definition: dict, step: dict, key: str) -> str:
        if step.get('interactive'):
            return 'success'
        executor = step['executor']
        command = [part for part in step.get('command') or [] if part != '--change']
        external = executor == 'human' or executor == 'script' and not command
        gates = process_config.gate_paths(step)
        if external and (not self.external(step)):
            raise Blocked(msg('runtime_stage_needs_an_external_executor') + key)
        record = self.records.get(key, {})
        snapshot = self.snapshot()
        done = pipeline_facts.facts(step)
        known = [fact for fact in done if fact.journaled]
        actions = pipeline_facts.actions()
        acts = [actions[fact.then] for fact in known if fact.then]
        historical = any(fact.history for fact in known)
        once = any(fact.once for fact in done)
        earlier = record.get('snapshot', {})
        if (historical or once) and self.valid(record, earlier) and all((earlier.get(field) == snapshot[field] for field in ('task', 'policy', 'composition'))):
            observed = once or self.external(step)
            old_head = earlier.get('head', '')
            ancestry = git_run('merge-base', '--is-ancestor', old_head, snapshot['head'], cwd=self.runtime.path, check=False) if old_head and not once else None
            if observed and (once or ancestry is not None and ancestry.returncode == 0):
                return 'success'
        stage, name = key.split('/', 1)
        process = next(entry['process'] for entry in self.steps if entry['id'] == stage)
        if any(self.valid(self.records.get(entry['id'] + '/' + name, {}), snapshot)
               for entry in self.steps if entry['process'] == process and entry['id'] != stage):
            return 'success'
        expected = bool(record.get('audit')) if executor == 'agent' and not acts else True
        if command:
            argv = self.based(command, bool(step.get('base')))
            expected = any(item.get('argv') == argv for item in record.get('commands', []))
        expected = expected and len(record.get('commands', [])) >= len({gate for gate, _ in gates})
        if expected and self.valid(record, snapshot):
            if acts:
                self.external(step)
            return 'success'
        if self.args.command == 'verify':
            raise Blocked(msg('runtime_missing_or_stale_mandatory_stage_evidence') + key)
        record = {'outcome': 'running', 'input': snapshot, 'snapshot': snapshot, 'commands': []}
        self.records[key] = record
        self.save()
        if external:
            record['external'] = self.external(step)
            if not record['external']:
                raise Blocked(msg('runtime_stage_needs_an_external_executor') + key)
        elif acts:
            for found in acts:
                found.apply(self, step)
            record['external'] = self.external(step)
        elif command:
            before = self.snapshot()
            record['commands'].append(self.command(self.based(command, bool(step.get('base'))), key))
            if self.snapshot() != before:
                raise Blocked(msg('runtime_command_changed_the_verified_source_snapshot') + key)
        elif executor == 'agent':
            if any(fact.first for fact in known):
                try:
                    record['external'] = self.external(step)
                except (Blocked, GitError):
                    record['agent'] = self.agent(definition, step, key, False)
            else:
                record['agent'] = self.agent(definition, step, key, False)
            record['external'] = self.external(step)
            record['audit'] = self.agent(definition, step, key, True)
            if record['audit']['decision'] != 'approve':
                record['outcome'] = record['audit']['decision']
                self.save()
                self.answered = step
                return record['outcome']
        else:
            raise Blocked(msg('runtime_stage_needs_an_external_executor') + key)
        if step.get('workflow') and not self.observed(step):
            raise Blocked(msg('runtime_workflow_completion_must_be_observed_externally') + workflow(step['workflow']))
        for gate, base in gates:
            if gate in command:
                continue
            argv = self.based([sys.executable, gate] if gate.endswith('.py') else [bash(), gate], base)
            before = self.snapshot()
            record['commands'].append(self.command(argv, key + '-gate-' + Path(gate).stem))
            if self.snapshot() != before:
                raise Blocked(msg('runtime_a_gate_changed_the_verified_snapshot') + gate)
        record['snapshot'] = self.snapshot()
        record['outcome'] = 'success'
        self.save()
        return 'success'

    def run_stage(self, stage: dict, definition: dict, skipped: tuple = ()) -> tuple[str, bool]:
        for step in definition.get('steps', []):
            if step['id'] in skipped:
                continue
            key = stage['id'] + '/' + step['id']
            outcome = self.run_step(definition, step, key)
            if outcome != 'success':
                return outcome, False
            actions = pipeline_facts.actions()
            for fact in pipeline_facts.journaled(step):
                if fact.after:
                    actions[fact.after].apply(self, step)
            if self.args.until in (key, step['id']):
                return 'success', True
        return 'success', False

    def verdict(self, definition: dict, request: bool = False) -> str | None:
        judged = [step for step in definition.get('steps', []) if 'reviewed' in step.get('done', [])]
        if not judged:
            return None
        self.answered = judged[0]
        return facts_review.judged(self, request)

    def settled(self) -> int:
        found = engine.readiness_step(self.steps)
        if not found:
            raise Blocked(msg('runtime_missing_process_definition') + self.args.pipeline)
        stage, step = found
        index = self.steps.index(stage)
        ready = self.records.get(stage['id'] + '/' + step['id'], {})
        if not self.valid(ready, ready.get('snapshot', {})):
            raise Blocked(msg('runtime_merged_pr_has_no_prior_verified_ready_record_for_this_task_no_act'))
        if ready.get('external', {}).get('head') != self.change().head_sha:
            raise Blocked(msg('runtime_merged_head_differs_from_the_previously_verified_ready_head'))
        steps = self.processes[stage['process']]['steps']
        merged = next(position for position, item in enumerate(steps)
                      if 'merged' in item.get('done', []))
        before = tuple(item['id'] for item in steps[:merged])
        for entry in self.steps[index:]:
            skipped = before if entry is stage else ()
            outcome, reached = self.run_stage(entry, self.processes.get(entry['process'], {}), skipped)
            if outcome != 'success':
                raise Blocked(msg('runtime_post_merge_completion_is_blocked'))
            if reached or self.args.until == entry['id']:
                return 0
        return 0

    def run(self) -> int:
        if self.args.change and self.change().state == 'merged':
            return self.settled()
        completed, position = (set(), 0)
        while position < len(self.steps):
            stage = self.steps[position]
            name = stage['id']
            if not set(stage.get('requires', [])).issubset(completed):
                raise Blocked(msg('runtime_incomplete_process_dependencies') + name)
            definition = self.processes.get(stage['process'])
            if not definition or not definition.get('steps'):
                raise Blocked(msg('runtime_missing_process_definition') + stage['process'])
            print(msg('pipeline_run_stage', name), flush=True)
            outcome = self.verdict(definition, request=self.args.command == 'run')
            if outcome is None:
                outcome, reached = self.run_stage(stage, definition)
                if reached:
                    return 0
            if outcome == 'changes':
                transition = self.answered.get('transitions', {}).get('changes')
                if not transition or self.args.command == 'verify':
                    raise Blocked(msg('runtime_changes_require_implementation') + name)
                visits = self.state['transitions'].get(name, 0) + 1
                if visits >= transition['limit']:
                    raise Blocked(msg('runtime_bounded_changes_budget_exhausted'))
                self.state['transitions'][name] = visits
                target = transition['target']
                position = next((index for index, entry in enumerate(self.steps) if entry['id'] == target))
                affected = {entry['id'] for entry in self.steps[position:]}
                self.state['records'] = {key: value for key, value in self.records.items() if key.partition('/')[0] not in affected or self.once(key)}
                self.records = self.state['records']
                completed -= affected
                self.save()
                continue
            if outcome not in ('success', 'approved'):
                raise Blocked(msg('runtime_process_did_not_approve') + name + ': ' + outcome)
            completed.add(name)
            if self.args.until == name:
                return 0
            position += 1
        return 0
