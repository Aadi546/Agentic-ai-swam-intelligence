"""Run: python -m streamlit run dashboard/repositories.py"""
import os

import httpx
import streamlit as st
from dotenv import load_dotenv

from src.repair.dashboard_client import call_api as call

load_dotenv()
st.set_page_config(page_title="Repository Repair", layout="wide")
st.title("Repository Repair")
st.sidebar.caption("Backend authentication configured" if os.getenv("REPAIR_API_TOKEN") else "Backend authentication not configured")


try:
    repos = call("GET", "/repositories")
    st.subheader("Live service monitoring")
    st.caption("Prepare a versioned demo, start its monitored deployment, then send an HTTP request. The collector detects emitted failures automatically.")
    with st.expander("Prepare a managed live demo"):
        demo_language = st.selectbox("Service language", ["python", "node"])
        faulty = st.checkbox("Deploy faulty demonstration version", value=True)
        if st.button("Prepare versioned service"):
            call("POST", f"/managed-demos/{demo_language}", json={"faulty": faulty})
            st.rerun()
    deployable = [p for p in repos if p.get("service_command") and p["enabled"]]
    if deployable:
        service_repo = st.selectbox("Service to start", [p["full_name"] for p in deployable])
        if st.button("Start monitored deployment"):
            call("POST", "/deployments", json={"repo": service_repo})
            st.rerun()
    for deployment in call("GET", "/deployments"):
        if deployment["active"]:
            st.write(f"{deployment['repo']} · {deployment['commit'][:8]} · {deployment.get('events', 0)} observed events")
            st.link_button("Open running service", deployment["url"])
            if deployment.get("error"):
                st.warning(deployment["error"])
            if st.button("Stop service", key="stop" + deployment["id"]):
                call("POST", f"/deployments/{deployment['id']}/stop")
                st.rerun()
    st.caption("Local demos use the real model and Podman. GitHub publication requires a connected GitHub App.")
    left, right = st.columns(2)
    if left.button("Run Python demo"):
        call("POST", "/demos/python")
        st.rerun()
    if right.button("Run Node demo"):
        call("POST", "/demos/node")
        st.rerun()
    st.sidebar.write("Enabled repositories", [r["full_name"] for r in repos if r["enabled"]])
    with st.expander("Register or update an approved repository profile"):
        profile = st.text_area("Profile JSON", height=200)
        if st.button("Save profile"):
            st.json(call("PUT", "/repositories", json=__import__('json').loads(profile)))
    with st.expander("Investigate a reported bug"):
        repo = st.selectbox("Repository", [r["full_name"] for r in repos])
        summary = st.text_area("Observed behavior and expected behavior")
        if st.button("Queue investigation"):
            call("POST", "/incidents", json={"repo": repo, "summary": summary})
            st.rerun()
    if st.button("Refresh"):
        st.rerun()
    incidents = call("GET", "/incidents")
    for incident in incidents:
        with st.expander(f"{incident['repo']} · {incident['status']} · {incident['id'][:8]}"):
            st.write("Commit", incident["sha"])
            version = incident.get("workflow_version", 1)
            st.caption(f"Workflow v{version} · Stage: {incident.get('stage', incident['status'])} · Model requests: {incident.get('model_calls', 0)} / {32 if version == 2 else 20}")
            if incident.get("occurrences"):
                st.write("Grouped error occurrences", incident["occurrences"])
            st.json(incident["details"])
            if incident.get("reason"):
                st.warning(incident["reason"])
            if incident['status'] == 'BLOCKED' and incident.get('workflow_version') == 2 and st.button('Resume blocked agent turn', key='resume' + incident['id']):
                call('POST', f"/incidents/{incident['id']}/resume")
                st.rerun()
            if incident.get("hypotheses"):
                st.write("Competing hypotheses")
                for hypothesis in incident["hypotheses"]["hypotheses"]:
                    st.write(f"{hypothesis['id']} · {hypothesis['status']}: {hypothesis['explanation']}")
                    st.json({k: hypothesis[k] for k in ("supporting", "contradicting", "missing")})
            alternatives = incident.get("candidates", {})
            if alternatives:
                st.write("Alternative repairs — same frozen test bundle")
                columns = st.columns(2)
                for index, author in enumerate(("A", "B")):
                    if author in alternatives:
                        result = alternatives[author]
                        with columns[index]:
                            st.write(f"Author {author} · version {result['version']}")
                            st.write("Verified", result.get("verified", False), "Eligible", result.get("eligible", False))
                            if result.get("diff"):
                                st.code(result["diff"], language="diff")
                            st.json(result.get("review", {"error": result.get("error")}))
                if incident.get("selection"):
                    st.write("Selection rationale", incident["selection"])
                    if len(alternatives) == 2 and alternatives['A'].get('diff') and alternatives['A'].get('diff') == alternatives['B'].get('diff'):
                        st.info('The independent authors converged on the same patch. This is one distinct repair, not two different fixes.')
            candidate = incident.get("candidate")
            if candidate:
                st.write(candidate["summary"])
                st.code(candidate["diff"], language="diff")
                st.json(candidate["verification"])
                st.write("Independent review:", candidate["review"]["explanation"])
                st.download_button("Download patch", candidate["diff"], file_name="repair.diff", key="dl" + incident["id"])
            if incident["status"] == "AWAITING_APPROVAL":
                profile_source = next((p["source"] for p in repos if p["full_name"] == incident["repo"]), "github")
                approval_label = "Approve local demo patch" if profile_source == "demo" else "Approve exact patch and create local branch" if profile_source == "local" else "Approve exact patch and publish draft PR"
                for approved, label in ((True, approval_label), (False, "Reject")):
                    if st.button(label, key=str(approved) + incident["id"]):
                        call("POST", f"/incidents/{incident['id']}/decision", json={"candidate_hash": candidate["hash"], "base_sha": candidate["base_sha"], "approved": approved})
                        st.rerun()
            if incident.get("publication"):
                if incident["publication"].get("url"):
                    st.link_button("Open pull request", incident["publication"]["url"])
                else:
                    st.write("Approved local Git branch", incident["publication"]["branch"])
                st.json(incident.get("remote_ci", []))
                if incident.get("branch_changed"):
                    st.info("The branch contains changes made after the agent's publication.")
            st.json(call("GET", f"/incidents/{incident['id']}/events"))
except (httpx.HTTPError, ValueError) as exc:
    st.error(f"API request failed: {exc}")
