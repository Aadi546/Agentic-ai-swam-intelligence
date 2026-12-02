"""Durable investigation graph. Approval resumes the exact checkpointed candidate."""
import json
import shutil
import sqlite3
from pathlib import Path
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .agents import ModelGateway
from .github import GitHub
from .index import EvidenceIndex
from .models import Diagnosis, Repair, Reproduction, Review, digest
from .queue_lifecycle import WorkCancelled
from .runtime import PodmanRunner, apply_edits, changes, redact
from .store import Store


class Flow(TypedDict, total=False):
    id: str
    candidate: dict
    status: str


class RepairService:
    def __init__(self, directory, gateway=None, runner=None, github_factory=GitHub, semantic=False, workflow_version=2):
        self.root = Path(directory).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.default_version = workflow_version
        self.store = Store(self.root / "platform.sqlite", workflow_version)
        self.gateway = gateway or ModelGateway(self.store)
        self.runner = runner or PodmanRunner()
        self.github_factory = github_factory
        self.index = EvidenceIndex(self.root / "evidence.sqlite", semantic)
        self.connection = sqlite3.connect(self.root / "checkpoints.sqlite", check_same_thread=False)
        graph = StateGraph(Flow)
        graph.add_node("investigate", self.investigate)
        graph.add_node("approval", self.approval)
        graph.add_node("publish", self.publish)
        graph.add_edge(START, "investigate")
        graph.add_conditional_edges("investigate", lambda s: "approval" if s["status"] == "AWAITING_APPROVAL" else END)
        graph.add_conditional_edges("approval", lambda s: "publish" if s["status"] == "APPROVED" else END)
        graph.add_edge("publish", END)
        self.graph = graph.compile(checkpointer=SqliteSaver(self.connection))
        self._team = None
        self._public_team = None

    def graph_for(self, incident):
        if incident.get('workflow_version') == 3:
            if self._public_team is None:
                from .team_v3 import PublicAgentTeam
                self._public_team = PublicAgentTeam(self, SqliteSaver(self.connection))
            return self._public_team.graph
        if incident.get("workflow_version", 1) == 1:
            return self.graph
        if self._team is None:
            from .team import AgentTeam
            self._team = AgentTeam(self, SqliteSaver(self.connection))
        return self._team.graph

    def config(self, identifier):
        return {"configurable": {"thread_id": identifier}}

    def profile_for(self, incident):
        from .models import RepositoryProfile
        current = self.store.profile(incident['repo'])
        saved = RepositoryProfile.model_validate(incident['profile_snapshot']) if incident.get('profile_snapshot') else current
        if saved is not None and current is not None:
            saved = saved.model_copy(update={k: getattr(current, k) for k in ('enabled', 'publication_enabled', 'ci_spending_confirmed')})
        return saved

    def source_for(self, profile):
        if profile.source == 'github_public':
            from .public_github import PublicGitHub
            source = PublicGitHub(profile.full_name, profile.snapshot_sha)
            source.cutoff = profile.evidence_cutoff or ''
            return source
        if profile.source == "demo":
            from .demo_source import DemoSource
            return DemoSource(profile)
        if profile.source == "local":
            from .local_repository import LocalRepository
            return LocalRepository(profile)
        source = self.github_factory(profile.installation_id)
        source.repository = profile.full_name
        return source

    def artifact_dir(self, identifier):
        if len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
            raise ValueError("Invalid incident ID")
        path = self.root / "artifacts" / identifier
        path.mkdir(parents=True, exist_ok=True)
        return path

    def investigate(self, state):
        identifier = state["id"]
        incident = self.store.incident(identifier)
        profile = self.profile_for(incident)
        if not profile or not profile.enabled:
            raise ValueError("Repository is not enabled")
        gh = self.source_for(profile)
        artifacts = self.artifact_dir(identifier)
        # Each invocation uses a new workspace; snapshots from interrupted nodes are never trusted.
        import tempfile
        with tempfile.TemporaryDirectory(prefix="repair-", dir=self.root) as workspace:
            baseline = Path(workspace) / "baseline"
            gh.snapshot(profile.full_name, incident["sha"], baseline)
            self.index.build(profile.full_name, incident["sha"], baseline)
            details = dict(incident["details"])
            if incident["trigger"] == "ci":
                details["logs"] = redact(gh.failure_logs(profile.full_name, details["run_id"]))
            evidence = self.index.search(profile.full_name, incident["sha"], [json.dumps(details)])
            context = {"incident": details, "trigger": incident["trigger"], "profile": profile.model_dump(), "evidence": evidence}
            triage = self.gateway.ask(identifier, profile, "triage", context, Diagnosis)
            if triage.classification != "application":
                return self.finish(identifier, "NEEDS_HUMAN", reason=triage.summary)
            for hop in range(2):
                evidence = self.index.search(profile.full_name, incident["sha"], triage.queries or [triage.summary])
                context.update(evidence=evidence, diagnosis=triage.model_dump())
                triage = self.gateway.ask(identifier, profile, "investigator", context, Diagnosis)
                if triage.classification != "application":
                    return self.finish(identifier, "NEEDS_HUMAN", reason=triage.summary)
                if triage.evidence and set(triage.evidence).issubset({e["source"] for e in evidence}):
                    break
                context["feedback"] = "Use only exact source identifiers from the supplied evidence. Request more evidence if necessary."
            valid_sources = {e["source"] for e in evidence}
            if not triage.evidence or not set(triage.evidence).issubset(valid_sources):
                return self.finish(identifier, "NEEDS_HUMAN", reason="Diagnosis lacks valid evidence citations")
            context.update(diagnosis=triage.model_dump(), evidence=evidence)
            baseline_checks = self.runner.checks(baseline, profile)
            context["baseline_checks"] = baseline_checks
            existing_reproduction = None
            index = 0
            for package in profile.packages:
                for command in package.checks:
                    result = baseline_checks[index]
                    index += 1
                    test_command = command[:3] == ["python", "-m", "pytest"] or command == ["npm", "test"]
                    marker = next((m for m in ("ERR_ASSERTION", "AssertionError", "TypeError", "KeyError", "ZeroDivisionError") if m in result["output"]), None)
                    if test_command and result["code"] == 1 and marker:
                        existing_reproduction = Reproduction(edits=[], command=command, package=package.path,
                            failure_marker=marker, explanation="Existing repository regression test already reproduces the observed failure; preserve it unchanged.")
            if incident["trigger"] not in ("ci", "demo") and any(r["code"] != 0 for r in baseline_checks) and existing_reproduction is None:
                return self.finish(identifier, "BASELINE_FAILING", verification=baseline_checks)
            for attempt in range(min(4, incident.get("max_candidates", 3))):
                self.store.update(identifier, attempts=attempt + 1)
                candidate_dir = Path(workspace) / f"candidate-{attempt}"
                shutil.copytree(baseline, candidate_dir)
                reproduction = existing_reproduction or self.gateway.ask(identifier, profile, "reproducer", context, Reproduction)
                if existing_reproduction:
                    self.store.event(identifier, "reproducer", {**reproduction.model_dump(), "existing_test_reused": True})
                package = next((p for p in profile.packages if p.path == reproduction.package), None)
                if package is None:
                    raise ValueError("Unknown reproduction package")
                # Agent selects test paths, but not arbitrary shell/interpreter commands.
                command = reproduction.command
                if package.language == "python":
                    valid_command = len(command) >= 4 and command[:3] == ["python", "-m", "pytest"] and all(not arg.startswith('-') for arg in command[3:])
                else:
                    valid_command = command == ["npm", "test", "--", "--runInBand"] or command == ["npm", "test"]
                if existing_reproduction:
                    valid_command = command in package.checks
                if not valid_command:
                    raise ValueError("Unsupported reproduction test command")
                if package.language == "python" and not existing_reproduction:
                    from .runtime import is_test
                    for arg in command[3:]:
                        rel = (Path(package.path) / arg.split("::")[0]).as_posix()
                        if not is_test(profile, rel):
                            raise ValueError("Reproduction command must select test paths")
                try:
                    apply_edits(candidate_dir, reproduction.edits, profile, tests_only=True)
                except (ValueError, SyntaxError) as exc:
                    context["feedback"] = str(exc)
                    continue
                before = self.runner.execute(candidate_dir, package, command).model_dump()
                if before["code"] != 1 or reproduction.failure_marker not in before["output"]:
                    context["feedback"] = {"reproduction_not_established": before}
                    continue
                context.update(reproduction=reproduction.model_dump(), baseline_failure=before)
                repair = self.gateway.ask(identifier, profile, "repair author", context, Repair)
                try:
                    apply_edits(candidate_dir, repair.edits, profile, source_only=True)
                    files, diff = changes(baseline, candidate_dir)
                except (ValueError, SyntaxError) as exc:
                    context["feedback"] = str(exc)
                    continue
                after = self.runner.execute(candidate_dir, package, command).model_dump()
                checks = self.runner.checks(candidate_dir, profile)
                context.update(diff=diff, verification={"before": before, "after": after, "checks": checks})
                if after["code"] != 0 or any(r["code"] != 0 for r in checks):
                    context["feedback"] = context["verification"]
                    continue
                review = self.gateway.ask(identifier, profile, "independent reviewer", {
                    "objective": details, "diagnosis": triage.model_dump(), "evidence": evidence,
                    "reproduction": reproduction.model_dump(), "existing_regression_reused": bool(existing_reproduction),
                    "diff": diff, "verification": context["verification"],
                    "instruction": "Reject weakened tests, symptom suppression or unjustified behavior changes."}, Review)
                if not review.accepted:
                    context["feedback"] = review.explanation
                    continue
                candidate = {"base_sha": incident["sha"], "files": files, "diff": diff, "summary": repair.explanation,
                             "verification": context["verification"], "review": review.model_dump(), "evidence": json.dumps(evidence)}
                candidate["hash"] = digest(json.dumps(candidate, sort_keys=True))
                (artifacts / "candidate.json").write_text(json.dumps(candidate, indent=2), encoding="utf-8")
                (artifacts / "patch.diff").write_text(diff, encoding="utf-8")
                self.store.update(identifier, status="AWAITING_APPROVAL", candidate=candidate)
                self.store.event(identifier, "verified_candidate", {"hash": candidate["hash"]})
                return {"candidate": candidate, "status": "AWAITING_APPROVAL"}
            return self.finish(identifier, "NEEDS_HUMAN", reason="Three candidates exhausted", feedback=context.get("feedback"))

    def finish(self, identifier, status, **details):
        self.store.update(identifier, status=status, **details)
        self.store.event(identifier, status, details)
        return {"status": status}

    def approval(self, state):
        decision = interrupt({"candidate_hash": state["candidate"]["hash"], "base_sha": state["candidate"]["base_sha"]})
        if decision["candidate_hash"] != state["candidate"]["hash"] or decision["base_sha"] != state["candidate"]["base_sha"]:
            raise ValueError("Approval does not match candidate")
        self.store.event(state["id"], "human_decision", decision)
        return self.finish(state["id"], "APPROVED" if decision["approved"] else "REJECTED")

    def publish(self, state):
        self.store.check_active(state['id'])
        incident = self.store.incident(state["id"])
        profile = self.profile_for(incident)
        if profile and profile.source == 'github_public':
            decision = self.store.get('decision:' + state['id'], {})
            if not decision.get('approved') or decision.get('candidate_hash') != state['candidate']['hash'] or decision.get('base_sha') != state['candidate']['base_sha']:
                raise ValueError('Exact-candidate human approval is required for GitHub publication')
            if not profile.enabled:
                return self.finish(state['id'], 'PUBLICATION_BLOCKED', reason='Repository has been disabled')
            publication = self.source_for(profile).publish(profile, incident, state['candidate'])
            result = self.finish(state['id'], 'PR_OPEN', publication=publication)
            self.store.remember(state['id'])
            return result
        if profile and profile.source == "demo":
            result = self.finish(state["id"], "LOCAL_PATCH_READY", reason="Local demonstration approved. No GitHub branch or PR was created.")
            self.store.remember(state["id"])
            return result
        if profile and profile.source == "local" and profile.enabled:
            source = self.source_for(profile)
            if source.head(profile) != state["candidate"]["base_sha"]:
                return self.finish(state["id"], "STALE", reason="Local Git baseline changed")
            publication = source.publish(profile, incident, state["candidate"])
            result = self.finish(state["id"], "PATCH_READY", publication=publication)
            self.store.remember(state["id"])
            return result
        if not profile or not profile.enabled or not profile.publication_enabled or not profile.ci_spending_confirmed:
            return self.finish(state["id"], "PUBLICATION_BLOCKED", reason="Enable publication and confirm CI spending controls")
        gh = self.github_factory(profile.installation_id)
        if gh.head(profile) != state["candidate"]["base_sha"]:
            return self.finish(state["id"], "STALE", reason="Default branch changed; queue a new investigation")
        if incident["trigger"] == "issue":
            issue = gh.request("GET", f"/repos/{profile.full_name}/issues/{incident['details']['number']}").json()
            if issue["updated_at"] != incident["details"]["updated_at"] or issue["state"] != "open":
                return self.finish(state["id"], "STALE", reason="Issue changed or closed")
        publication = gh.publish(profile, incident, state["candidate"])
        result = self.finish(state["id"], "PR_OPEN", publication=publication)
        self.store.remember(state["id"])
        return result

    def work_once(self):
        incident = self.store.claim()
        if not incident:
            return False
        identifier = incident["id"]
        try:
            graph = self.graph_for(incident)
            config = self.config(identifier) | {"recursion_limit": 100}
            checkpoint = graph.get_state(config)
            if checkpoint.next:
                result = graph.invoke(None, config)
            elif checkpoint.values:
                self.store.update(identifier, status=checkpoint.values.get("status", "BLOCKED"))
                return True
            else:
                result = graph.invoke({"id": identifier}, config)
            if result.get("status") == "AWAITING_APPROVAL":
                self.store.update(identifier, status="AWAITING_APPROVAL")
        except WorkCancelled:
            self.finish(identifier, 'CANCELLED', reason='Cancelled by operator; artifacts preserved')
        except Exception as exc:  # noqa: BLE001 -- durable worker failure boundary
            status = 'CANCELLED' if self.store.incident(identifier).get('cancel_requested') else 'BLOCKED'
            self.finish(identifier, status, reason=redact(str(exc)))
        return True

    def decide(self, identifier, decision):
        self.store.check_active(identifier)
        incident = self.store.incident(identifier)
        if incident["status"] != "AWAITING_APPROVAL":
            raise ValueError("Incident is not awaiting approval")
        candidate = incident["candidate"]
        if decision.candidate_hash != candidate["hash"] or decision.base_sha != candidate["base_sha"]:
            raise ValueError("Stale candidate approval")
        # Queue resume for the worker, never execute model/PR calls in the API thread.
        self.store.queue_decision(identifier, decision)

    def resume_blocked(self, identifier):
        self.store.check_active(identifier)
        incident = self.store.incident(identifier)
        if incident.get('workflow_version', 1) not in (2, 3) or incident['status'] != 'BLOCKED':
            raise ValueError('Only blocked v2/v3 work can resume its checkpoint')
        profile = self.profile_for(incident)
        pinned = profile and incident.get('workflow_version') == 3 and profile.snapshot_sha == incident['sha']
        if not profile or not profile.enabled or (not pinned and self.source_for(profile).head(profile) != incident['sha']):
            raise ValueError('Source changed or disabled; start a new incident')
        if not self.graph_for(incident).get_state(self.config(identifier)).next:
            raise ValueError('No resumable checkpoint')
        return self.store.update(identifier, status='QUEUED', reason=None)

    def resume_decisions(self):
        for incident in self.store.incidents(include_archived=False):
            if incident["status"] not in ("DECISION_QUEUED", "APPROVED"):
                continue
            try:
                graph = self.graph_for(incident)
                config = self.config(incident["id"]) | {"recursion_limit": 100}
                checkpoint = graph.get_state(config)
                if checkpoint.next == ("publish",):
                    graph.invoke(None, config)
                elif checkpoint.next:
                    graph.invoke(Command(resume=self.store.get("decision:" + incident["id"])), config)
                elif incident["status"] == "APPROVED":
                    decision = self.store.get("decision:" + incident["id"], {})
                    if not decision.get("approved") or decision.get("candidate_hash") != incident["candidate"]["hash"]:
                        raise ValueError("No matching publication approval")
                    self.publish({"id": incident["id"], "candidate": incident["candidate"]})
            except WorkCancelled:
                self.finish(incident['id'], 'CANCELLED', reason='Cancelled by operator; artifacts preserved')
            except Exception as exc:  # noqa: BLE001 -- publication failure must remain retryable
                self.finish(incident["id"], "PUBLICATION_BLOCKED", reason=redact(str(exc)))
