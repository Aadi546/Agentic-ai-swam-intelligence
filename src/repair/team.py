"""Checkpointed multi-agent graph with isolated alternatives and frozen tests."""
import json
import shutil
import time
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .models import Diagnosis, Repair, Reproduction, digest
from .runtime import apply_edits, changes, is_test, target
from .team_models import CandidateReview, HypothesisAssessment, TestPlan, ToolAction
from .team_tools import TeamTools, evidence, source_kind


class TeamState(TypedDict, total=False):
    id: str
    status: str
    baseline: str
    evidence: list[dict]
    hypotheses: dict
    round: int
    action: dict
    observations: list[dict]
    bundle: dict
    candidates: dict
    revisions: dict
    candidate: dict
    route: str
    feedback: list[str]
    next_author: str


class AgentTeam:
    max_rounds = 3
    tool_factory = TeamTools
    repair_schema = Repair

    def author_context(self, state):
        return self.context(state)

    def candidate_feedback(self, previous):
        return {k: previous.get(k) for k in ('proposal', 'verification', 'review', 'error')} if previous else None
    def __init__(self, service, checkpointer):
        self.service = service
        graph = StateGraph(TeamState)
        nodes = {"prepare": self.prepare, "hypothesis": self.hypothesis, "retrieval": self.retrieval,
                 "tool": self.tool, "tests": self.tests, "select": self.select,
                 "approval": service.approval, "publish": service.publish}
        for author in ("A", "B"):
            nodes["author_" + author] = lambda s, author=author: self.author(s, author)
            nodes["verify_" + author] = lambda s, author=author: self.verify(s, author)
            nodes["review_" + author] = lambda s, author=author: self.review(s, author)
        for name, node in nodes.items():
            graph.add_node(name, node)
        graph.add_edge(START, "prepare")
        graph.add_conditional_edges("prepare", lambda s: "hypothesis" if s["status"] == "RUNNING" else END)
        graph.add_conditional_edges("hypothesis", lambda s: s["route"])
        graph.add_edge("retrieval", "tool")
        graph.add_edge("tool", "hypothesis")
        graph.add_conditional_edges("tests", lambda s: s.get("next_author", "author_A") if s["status"] == "RUNNING" else END)
        graph.add_edge("author_A", "verify_A")
        graph.add_edge("verify_A", "review_A")
        graph.add_conditional_edges("review_A", lambda s: "author_B" if "B" not in s.get("candidates", {}) else "select")
        graph.add_edge("author_B", "verify_B")
        graph.add_edge("verify_B", "review_B")
        graph.add_edge("review_B", "select")
        graph.add_conditional_edges("select", lambda s: s["route"])
        graph.add_conditional_edges("approval", lambda s: "publish" if s["status"] == "APPROVED" else END)
        graph.add_edge("publish", END)
        self.graph = graph.compile(checkpointer=checkpointer)

    def incident(self, state):
        return self.service.store.incident(state["id"])

    def profile(self, state):
        profile = self.service.profile_for(self.incident(state))
        if not profile or not profile.enabled:
            raise ValueError("Repository is disabled")
        return profile

    def write(self, state, name, value):
        path = self.service.artifact_dir(state["id"]) / name
        path.write_text(json.dumps(value, indent=2), encoding="utf-8")

    def task(self, state, role, context, schema):
        self.service.store.check_active(state['id'])
        profile = self.profile(state)
        key = digest(json.dumps([role, context, schema.__name__], sort_keys=True))
        saved = self.service.store.get("task:" + state["id"] + ':' + key)
        if saved is not None:
            return schema.model_validate(saved)
        self.service.store.update(state['id'], stage=role)
        self.service.store.event(state["id"], "agent_started", {"role": role, "task": key})
        started = time.monotonic()
        try:
            result = self.service.gateway.ask(state["id"], profile, role, context, schema)
        except Exception as exc:
            self.service.store.event(state['id'], 'agent_blocked', {'role': role, 'task': key, 'error': str(exc), 'elapsed_seconds': round(time.monotonic() - started, 3)})
            raise
        self.service.store.put("task:" + state["id"] + ':' + key, result.model_dump())
        self.service.store.event(state["id"], "agent_completed", {"role": role, "task": key, 'elapsed_seconds': round(time.monotonic() - started, 3)})
        return result

    def context(self, state):
        incident = self.incident(state)
        return {"objective": incident["details"], "commit": incident["sha"],
                "evidence": state.get("evidence", []), "hypotheses": state.get("hypotheses"),
                "observations": state.get("observations", [])[-3:], "feedback": state.get("feedback", [])[-3:]}

    def stop(self, state, reason):
        self.service.finish(state["id"], "NEEDS_HUMAN", reason=reason)
        return {"status": "NEEDS_HUMAN", "route": END}

    def prepare(self, state):
        profile, incident = self.profile(state), self.incident(state)
        root = self.service.artifact_dir(state["id"]) / "baseline"
        if root.exists():
            shutil.rmtree(root)  # Fixed incident artifact path, never a user repository.
        source = self.service.source_for(profile)
        source.snapshot(profile.full_name, incident["sha"], root)
        self.service.index.build(profile.full_name, incident["sha"], root)
        memories = [{"source": "incident:" + m["id"], "content": json.dumps(m)} for m in self.service.store.memories(profile.full_name)]
        if memories:
            self.service.index.add_records(profile.full_name, incident["sha"], memories)
        details = dict(incident["details"])
        if incident["trigger"] == "ci":
            details["logs"] = source.failure_logs(profile.full_name, details["run_id"])
        hits = self.service.index.search(profile.full_name, incident["sha"], [json.dumps(details)], limit=6)
        records = [evidence(h["source"], source_kind(h['source']), h["content"], incident["sha"]).model_dump() for h in hits]
        if details.get("stack_trace") or details.get("logs"):
            records.append(evidence("runtime:" + state["id"], "runtime", json.dumps(details), incident["sha"]).model_dump())
        assessment = self.task(state, "triage", {"incident": details, "evidence": records}, Diagnosis)
        if assessment.classification != "application":
            return self.stop(state, assessment.summary)
        self.service.store.update(state["id"], status="RUNNING", stage="hypothesis")
        return {"baseline": str(root), "evidence": records, "round": 0, "observations": [],
                "candidates": {}, "revisions": {"A": 0, "B": 0}, "feedback": [], "status": "RUNNING"}

    def hypothesis(self, state):
        assessment = self.task(state, "hypothesis agent", self.context(state), HypothesisAssessment)
        valid = {e["id"] for e in state["evidence"]} | {e["source"] for e in state["evidence"]}
        for hypothesis in assessment.hypotheses:
            if not set(hypothesis.supporting + hypothesis.contradicting).issubset(valid):
                return self.stop(state, "Hypothesis contains an unknown evidence reference")
        self.service.store.update(state["id"], hypotheses=assessment.model_dump(), stage="hypothesis")
        chosen = next((h for h in assessment.hypotheses if h.id == assessment.selected_hypothesis), None)
        current_evidence = {ref for e in state['evidence'] if e['kind'] in ('code', 'runtime', 'experiment') for ref in (e['id'], e['source'])}
        ready = assessment.next_action == "ready" and chosen and chosen.status == "supported" and bool(set(chosen.supporting) & current_evidence)
        if ready and state["round"] > 0:
            route = "tests"
        elif assessment.next_action == "unresolved" or state["round"] >= self.max_rounds:
            return self.stop(state, "Investigation exhausted or evidence insufficient: " + assessment.brief)
        else:
            route = "retrieval"
        return {"hypotheses": assessment.model_dump(), "route": route}

    def retrieval(self, state):
        context = self.context(state)
        profile = self.profile(state)
        context["allowed_checks"] = [{"package_index": i, "checks": p.checks} for i, p in enumerate(profile.packages)]
        context["instruction"] = "Choose one action that distinguishes the competing hypotheses. Tool observations will return to the hypothesis agent."
        action = self.task(state, "retrieval agent", context, ToolAction)
        return {"action": action.model_dump()}

    def tool(self, state):
        action = ToolAction.model_validate(state["action"])
        key = "tool:" + state["id"] + ':' + digest(json.dumps([state["round"], state["action"]], sort_keys=True))
        observation = self.service.store.get(key)
        if observation is None:
            observation = self.tool_factory(self.service, self.profile(state), state["baseline"], self.incident(state)["sha"]).execute(action).model_dump()
            self.service.store.put(key, observation)
        known = {e["id"]: e for e in state["evidence"]}
        known.update({e["id"]: e for e in observation["evidence"]})
        records = list(known.values())
        self.service.store.event(state["id"], "tool_observation", observation)
        self.service.store.update(state["id"], evidence=records, stage="hypothesis")
        return {"evidence": records, "observations": state["observations"] + [observation], "round": state["round"] + 1}

    def execute_cached(self, state, root, package, command, content_hash):
        self.service.store.check_active(state['id'])
        key = "execution:" + state["id"] + ':' + digest(json.dumps([content_hash, package.model_dump(), command], sort_keys=True))
        saved = self.service.store.get(key)
        if saved is None:
            self.service.store.event(state['id'], 'check_started', {'command': command, 'package': package.path, 'image_digest': package.image})
            saved = self.service.runner.execute(root, package, command).model_dump()
            self.service.store.put(key, saved)
            self.service.store.event(state['id'], 'check_completed', {'package': package.path, 'image_digest': package.image, **saved})
        return saved

    def all_checks(self, state, root, content_hash):
        return [self.execute_cached(state, root, p, c, content_hash) for p in self.profile(state).packages for c in p.checks]

    def tests(self, state):
        if state.get("bundle"):
            return {}
        profile, incident = self.profile(state), self.incident(state)
        baseline = Path(state["baseline"])
        checks = self.all_checks(state, baseline, incident["sha"])
        reproduction = None
        offset = 0
        for package in profile.packages:
            for command in package.checks:
                result = checks[offset]
                offset += 1
                marker = next((m for m in ("ERR_ASSERTION", "AssertionError", "TypeError", "KeyError", "ZeroDivisionError") if m in result["output"]), None)
                if result["code"] == 1 and marker and (command[:3] == ["python", "-m", "pytest"] or command == ["npm", "test"]):
                    reproduction = Reproduction(command=command, package=package.path, failure_marker=marker, explanation="Unchanged existing regression")
        context = {**self.context(state), "profile": profile.model_dump(), "baseline_checks": checks,
                   "existing_reproduction": reproduction.model_dump() if reproduction else None}
        directory = Path(profile.packages[0].path) / profile.packages[0].test_paths[0]
        if directory.suffix:
            directory = directory.parent
        suffix = '.py' if profile.packages[0].language == 'python' else '.test.js'
        context['new_test_paths'] = [(directory / ('test_agent_challenge' + suffix)).as_posix(),
                                     (directory / ('test_agent_preservation' + suffix)).as_posix(),
                                     (directory / ('test_agent_reproduction' + suffix)).as_posix()]
        plan = self.task(state, "test agent", context, TestPlan)
        reproduction = reproduction or plan.reproduction
        if not reproduction:
            return self.stop(state, "No executable reproduction was proposed")
        package = next((p for p in profile.packages if p.path == reproduction.package), None)
        if package is None:
            return self.stop(state, "Unknown reproduction package")
        if reproduction.command not in package.checks:
            prefix = ["python", "-m", "pytest"] if package.language == "python" else ["node", "--test"]
            if reproduction.command[:len(prefix)] != prefix or len(reproduction.command) != len(prefix) + 1:
                return self.stop(state, "Reproduction must use configured checks or one new test path")
            rel = (Path(package.path) / reproduction.command[-1]).as_posix()
            if not is_test(profile, rel):
                return self.stop(state, "Reproduction path is outside registered tests")
        # Freeze all new tests before either author runs; author contexts exclude challenge implementation.
        test_root = self.service.artifact_dir(state["id"]) / "test-baseline"
        if test_root.exists():
            shutil.rmtree(test_root)
        shutil.copytree(baseline, test_root)
        all_edits = reproduction.edits + plan.challenge_edits + plan.preservation_edits
        apply_edits(test_root, all_edits, profile, tests_only=True)
        files = {e.path: target(test_root, e.path).read_text(encoding="utf-8") for e in all_edits}
        bundle_hash = digest(json.dumps({"files": files, "reproduction": reproduction.model_dump()}, sort_keys=True))
        before = self.execute_cached(state, test_root, package, reproduction.command, bundle_hash + ':baseline')
        if before["code"] != 1 or reproduction.failure_marker not in before["output"]:
            return self.stop(state, "Test bundle did not reproduce the intended baseline failure")
        extra_commands = []
        for edit in plan.challenge_edits + plan.preservation_edits:
            owners = [p for p in profile.packages if p.path == "." or edit.path.startswith(p.path.rstrip('/') + '/')]
            owner = max(owners, key=lambda p: len(p.path)) if owners else None
            if owner is None:
                return self.stop(state, "Test has no registered package")
            relative = Path(edit.path).relative_to(owner.path).as_posix()
            command = (["python", "-m", "pytest", relative] if owner.language == "python" else ["node", "--test", relative])
            extra_commands.append({"package": owner.path, "command": command})
            if edit in plan.preservation_edits:
                result = self.execute_cached(state, test_root, owner, command, bundle_hash + ':baseline')
                if result["code"] != 0:
                    return self.stop(state, "Behavior-preservation test fails on baseline")
        bundle = {"hash": bundle_hash, "files": files, "reproduction": reproduction.model_dump(), "before": before,
                  "extra_commands": extra_commands, "explanation": plan.explanation}
        self.write(state, "test-bundle.json", bundle)
        self.service.store.update(state["id"], test_bundle={"hash": bundle_hash, "files": list(files)}, stage="authors")
        return {"bundle": bundle}

    def author(self, state, author):
        versions = dict(state["revisions"])
        versions[author] += 1
        previous = state["candidates"].get(author)
        context = {**self.author_context(state), "profile": self.profile(state).model_dump(),
                   "reproduction": state["bundle"]["reproduction"],
                   "test_objective": state["bundle"]["explanation"],
                   "approach": "Minimal localized repair" if author == "A" else "Independent alternative preserving behavior and invariants",
                   "previous_own_candidate": self.candidate_feedback(previous), "candidate_version": versions[author]}
        # Challenge-test code and the other author's proposals are never included.
        try:
            proposal = self.task(state, "repair author " + author, context, self.repair_schema).model_dump()
            error = None
        except ValueError as exc:
            proposal, error = None, str(exc)
        candidates = dict(state["candidates"])
        if previous:
            self.write(state, f"candidate-{author}-{previous['version']}.json", previous)
        candidates[author] = {"author": author, "version": versions[author], "proposal": proposal, "error": error}
        return {"candidates": candidates, "revisions": versions}

    def verify(self, state, author):
        profile, incident = self.profile(state), self.incident(state)
        candidates = dict(state["candidates"])
        candidate = dict(candidates[author])
        if candidate["proposal"] is None:
            candidate["verified"] = False
            candidates[author] = candidate
            return {"candidates": candidates}
        root = self.service.artifact_dir(state["id"]) / f"workspace-{author}-{candidate['version']}"
        if root.exists():
            shutil.rmtree(root)
        shutil.copytree(state["baseline"], root)
        try:
            for path, content in state["bundle"]["files"].items():
                file = target(root, path)
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(content, encoding="utf-8")
            apply_edits(root, Repair.model_validate(candidate["proposal"]).edits, profile, source_only=True)
            for path, content in state["bundle"]["files"].items():
                if target(root, path).read_text(encoding="utf-8") != content:
                    raise ValueError("Frozen test bundle was modified")
            files, diff = changes(state["baseline"], root, [path for p in profile.packages for path in p.configuration_paths])
            fingerprint = digest(incident["sha"] + state["bundle"]["hash"] + json.dumps(files, sort_keys=True))
            reproduction = Reproduction.model_validate(state["bundle"]["reproduction"])
            package = next(p for p in profile.packages if p.path == reproduction.package)
            after = self.execute_cached(state, root, package, reproduction.command, fingerprint)
            checks = self.all_checks(state, root, fingerprint)
            for extra in state["bundle"]["extra_commands"]:
                owner = next(p for p in profile.packages if p.path == extra["package"])
                checks.append(self.execute_cached(state, root, owner, extra["command"], fingerprint))
            candidate.update(files=files, diff=diff, verified=after["code"] == 0 and all(r["code"] == 0 for r in checks),
                             verification={"before": state["bundle"]["before"], "after": after, "checks": checks},
                             test_bundle_hash=state["bundle"]["hash"], source_lines=sum(len(e.after.splitlines()) for e in Repair.model_validate(candidate["proposal"]).edits))
            candidate['repair_hash'] = digest(json.dumps({path: content for path, content in files.items() if not is_test(profile, path)}, sort_keys=True))
            candidate["changed_lines"] = sum(line.startswith(('+', '-')) and not line.startswith(('+++', '---')) for line in diff.splitlines())
        except (ValueError, SyntaxError, OSError) as exc:
            candidate.update(verified=False, error=str(exc))
        candidates[author] = candidate
        self.service.store.event(state["id"], "candidate_verified", {"author": author, "version": candidate["version"], "verified": candidate["verified"]})
        self.service.store.update(state["id"], candidates=candidates, stage="verification")
        return {"candidates": candidates}

    def review(self, state, author):
        candidates = dict(state["candidates"])
        candidate = dict(candidates[author])
        if candidate["verified"]:
            context = {"objective": self.incident(state)["details"], "evidence": state["evidence"],
                       "hypotheses": state["hypotheses"], "diff": candidate["diff"],
                       "verification": candidate["verification"], "test_bundle_hash": state["bundle"]["hash"],
                       "existing_regression_reused": not bool(state["bundle"]["reproduction"]["edits"])}
            try:
                result = self.task(state, "candidate reviewer", context, CandidateReview)
                candidate["review"] = result.model_dump()
                candidate["eligible"] = result.decision == "accept" and not any(f.blocking for f in result.findings)
            except ValueError as exc:
                candidate["review"] = {"decision": "revise", "findings": [], "explanation": "Reviewer output failed validation: " + str(exc)}
                candidate["eligible"] = False
        else:
            candidate["eligible"] = False
        candidates[author] = candidate
        self.write(state, f"candidate-{author}-{candidate['version']}.json", candidate)
        self.service.store.update(state["id"], candidates=candidates, stage="review")
        return {"candidates": candidates}

    def select(self, state):
        self.service.store.check_active(state['id'])
        eligible = [c for c in state["candidates"].values() if c.get("eligible")]
        # Give each unsuccessful author one independent revision before choosing.
        for author in ("A", "B"):
            candidate = state["candidates"].get(author)
            if candidate and not candidate.get("eligible") and state["revisions"][author] < 2:
                review = candidate.get("review", {})
                if review.get("decision") == "evidence" and state["round"] < self.max_rounds:
                    return {"route": "retrieval", "next_author": "author_" + author, "feedback": state["feedback"] + [review["explanation"]]}
                return {"route": "author_" + author}
        if not eligible:
            return self.stop(state, "Neither alternative met verification and review gates")
        if len(eligible) == 2 and eligible[0]['repair_hash'] == eligible[1]['repair_hash'] and state['revisions']['B'] < 2:
            return {'route': 'author_B', 'feedback': state['feedback'] + [
                'Your first proposal converged on another independent candidate. Consider a materially different safe repair without unnecessary changes. Repeating a justified fix is acceptable if no better alternative exists.']}
        chosen = min(eligible, key=lambda c: (c["changed_lines"], len(c["files"]), c["author"]))
        selection = {"selected_author": chosen["author"], "selected_version": chosen["version"],
                     "eligible": [c["author"] for c in eligible], "rule": "All gates first; then changed lines, file count, stable author ID",
                     "test_bundle_hash": state["bundle"]["hash"]}
        selection['distinct_repairs'] = len({c['repair_hash'] for c in eligible})
        selection['converged'] = len(eligible) > 1 and selection['distinct_repairs'] == 1
        candidate = {"base_sha": self.incident(state)["sha"], "files": chosen["files"], "diff": chosen["diff"],
                     "summary": chosen["proposal"]["explanation"], "verification": chosen["verification"],
                     "review": {"accepted": True, "explanation": chosen["review"]["explanation"]},
                     "evidence": json.dumps(state["evidence"]), "selection": selection}
        candidate["hash"] = digest(json.dumps(candidate, sort_keys=True))
        self.write(state, "candidate.json", candidate)
        self.write(state, "selection.json", selection)
        (self.service.artifact_dir(state["id"]) / "patch.diff").write_text(candidate["diff"], encoding="utf-8")
        self.service.store.update(state["id"], candidate=candidate, selection=selection, candidates=state["candidates"], status="AWAITING_APPROVAL", stage="approval")
        return {"candidate": candidate, "route": "approval", "status": "AWAITING_APPROVAL"}
