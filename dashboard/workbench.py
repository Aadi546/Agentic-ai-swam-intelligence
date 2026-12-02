"""GitHub-first operator workbench. Backend credentials never enter browser widgets."""
import os
from datetime import datetime

import httpx
import streamlit as st
from dotenv import load_dotenv

from src.repair.dashboard_client import call_api as call
from src.repair.public_github import repository_name

load_dotenv()
st.set_page_config(page_title='Autonomous AI SRE Swarm', page_icon='🔎', layout='wide')
st.title('Autonomous AI SRE Swarm')
st.caption('Analyse a real GitHub commit · investigate with specialist agents · verify in Podman · approve an exact repair')
st.sidebar.caption('Backend authentication configured' if os.getenv('REPAIR_API_TOKEN') else 'Backend authentication not configured')
st.sidebar.write('Inference', os.getenv('REPAIR_MODEL_PROVIDER', 'ollama'))
st.sidebar.caption('Local inference is the default. External model processing requires explicit repository permission.')


@st.cache_data(ttl=30)
def github_status():
    return call('GET', '/github/connection')


def load_snapshot(show_archived=False):
    suffix = '?include_archived=true' if show_archived else ''
    snapshot = {name: call('GET', path + suffix) for name, path in (
        ('repositories', '/repository-connections'), ('analyses', '/analyses'),
        ('incidents', '/incidents'), ('imports', '/repository-imports'))}
    snapshot['incidents'] = [item for item in snapshot['incidents'] if not item.get('ci_session_id')]
    return snapshot


def events(identifier, kind='incidents'):
    key = 'events:' + identifier
    prior = st.session_state.get(key, [])
    after = prior[-1]['seq'] if prior else 0
    fresh = call('GET', f'/{kind}/{identifier}/events?after={after}&limit=200')
    accumulated = prior + fresh
    st.session_state[key] = accumulated
    return accumulated


def timeline(records, status):
    roles = ['triage', 'discovery queries', 'discovery agent', 'hypothesis agent', 'retrieval agent', 'test agent', 'repair author A', 'repair author B', 'candidate reviewer']
    rows = {}
    for event in records:
        body, kind = event['body'], event['kind']
        role = body.get('role') if isinstance(body, dict) else None
        if role and kind in ('agent_started', 'agent_completed', 'agent_blocked'):
            row = rows.setdefault(role, {'Agent': role, 'Status': 'Queued', 'Completed turns': 0, 'Seconds': 0.0})
            row['Status'] = {'agent_started': 'Running', 'agent_completed': 'Completed', 'agent_blocked': 'Blocked'}[kind]
            if kind == 'agent_completed':
                row['Completed turns'] += 1
                row['Seconds'] += body.get('elapsed_seconds', 0)
    ended = status not in ('QUEUED', 'RUNNING', 'DECISION_QUEUED', 'APPROVED')
    for role in roles:
        if role not in rows:
            rows[role] = {'Agent': role, 'Status': 'Not required / skipped' if ended else 'Queued', 'Completed turns': 0, 'Seconds': 0.0}
    st.dataframe(list(rows.values()), hide_index=True, use_container_width=True)
    st.caption('Watcher, tool execution, sandbox checks and candidate selection are deterministic services. Agent decisions below are actual recorded outputs, not a simulated conversation.')
    for event in reversed(records):
        body = event['body']
        role = body.get('role', '') if isinstance(body, dict) else ''
        timestamp = datetime.fromtimestamp(event['at']).strftime('%H:%M:%S')
        with st.expander(f"{timestamp} · {event['kind']} {role} · #{event['seq']}"):
            if event['kind'] == 'tool_observation':
                st.write(body['action'].get('explanation', ''))
                st.code(str(body['action']))
                if body.get('error'):
                    st.warning(body['error'])
                for item in body.get('evidence', []):
                    if item.get('url'):
                        st.link_button(item['source'], item['url'])
                    st.code(item['content'])
            elif event['kind'] in ('check_completed', 'baseline_check'):
                st.write('Exit code', body.get('code'), 'Image', body.get('image_digest'))
                st.code(body.get('output', ''))
            else:
                st.json(body)


def choose_incident(incidents, key):
    if not incidents:
        st.info('No repair investigations yet. Import and analyse a repository to begin.')
        return None
    identifier = st.selectbox('Investigation', [i['id'] for i in incidents],
        format_func=lambda value: next(f"{'[Archived] ' if i.get('archived') else ''}{i['repo']} · {i['status']} · {value[:8]}" for i in incidents if i['id'] == value), key=key)
    return next(i for i in incidents if i['id'] == identifier)


def incident_header(incident, scope):
    st.write(f"**{incident['repo']}** · `{incident['sha']}`")
    st.write('Status:', incident['status'], 'Stage:', incident.get('stage', ''))
    cap = incident.get('model_call_limit', {1: 20, 2: 32, 3: 64}.get(incident.get('workflow_version', 1), 64))
    st.caption(f"Workflow v{incident.get('workflow_version', 1)} · Model requests {incident.get('model_calls', 0)}/{cap} · {incident.get('model_provider', os.getenv('REPAIR_MODEL_PROVIDER', 'ollama'))}")
    if incident.get('reason'):
        st.warning(incident['reason'])
    if incident.get('status') not in ('QUEUED', 'RUNNING', 'CANCEL_REQUESTED', 'DECISION_QUEUED', 'APPROVED'):
        hidden = incident.get('archived', False)
        if st.button('Restore investigation' if hidden else 'Hide investigation', key='visibility-' + scope + incident['id']):
            call('PUT', f"/incidents/{incident['id']}/archive", json={'archived': not hidden})
            st.rerun()
    if incident.get('workflow_version') in (2, 3) and incident['status'] == 'BLOCKED' and st.button('Resume blocked turn', key='resume-' + scope + incident['id']):
        call('POST', f"/incidents/{incident['id']}/resume")
        st.rerun()


try:
    github = github_status()
    if github.get('connected'):
        st.sidebar.success('GitHub connected: ' + github['login'])
    else:
        st.sidebar.info('Public reading is available. Sign in to increase API allowance and publish approved repairs.')
        st.sidebar.code('gh auth login --web --git-protocol https')
    if st.sidebar.button('Refresh GitHub connection'):
        github_status.clear()
        st.rerun()
    with st.form('import-repository'):
        url = st.text_input('Public GitHub repository URL', placeholder='https://github.com/owner/repository')
        ref = st.text_input('Branch, tag or commit (optional)', placeholder='Uses the actual default branch when empty')
        watch = st.checkbox('Watch this repository for new failures and changes')
        initial_provider = st.selectbox('Inference provider', ['ollama', 'groq', 'gemini'])
        initial_cloud = st.checkbox('Allow this public repository code to be sent to the selected API provider')
        submit = st.form_submit_button('Analyse repository', type='primary')
    if submit:
        requested_import = {'url': url, 'ref': ref or None, 'watch': watch,
            'model_provider': initial_provider, 'cloud_allowed': initial_cloud}
        try:
            result = call('POST', '/repository-imports', json=requested_import)
            st.session_state.pop('blocked_import', None)
            st.success('Import queued: ' + result['id'][:8])
            st.session_state['pending_repository'] = repository_name(url)
        except httpx.HTTPStatusError as exc:
            st.error(str(exc))
            if exc.response.status_code == 409:
                st.session_state['blocked_import'] = requested_import

    blocked_import = st.session_state.get('blocked_import')
    if blocked_import:
        blocked_name = repository_name(blocked_import['url'])
        archived_repository = next((r for r in call('GET', '/repository-connections?include_archived=true')
            if r['full_name'].lower() == blocked_name.lower() and r.get('archived')), None)
        if archived_repository:
            st.warning(blocked_name + ' is in archived history. Restore it to start a new analysis.')
            if st.button('Restore ' + blocked_name + ' and analyse', key='restore-blocked-import'):
                call('PUT', '/repository-connections/' + archived_repository['id'] + '/archive', json={'archived': False})
                call('POST', '/repository-imports', json=blocked_import)
                st.session_state.pop('blocked_import', None)
                st.rerun()

    live_updates = st.sidebar.toggle('Live updates', value=True,
        help='Pause screen updates without stopping any agents.')
    st.sidebar.button('Refresh now')
    show_archived = st.sidebar.toggle('Show archived history', value=False)
    snapshot = load_snapshot(show_archived)
    visible_names = {r['full_name'] for r in snapshot['repositories'] if not r.get('archived')}
    visible_names.update(j['url'] for j in snapshot['imports'] if not j.get('archived') and j.get('status') in ('QUEUED', 'RUNNING'))
    if len(visible_names) == 1:
        st.info('Current repository: ' + next(iter(visible_names)))
    active = any(not item.get('archived') and item.get('status') in ('QUEUED', 'RUNNING', 'DECISION_QUEUED', 'APPROVED')
        for name in ('imports', 'analyses', 'incidents') for item in snapshot[name])
    st.sidebar.caption('Live updates paused; agents continue working.' if not live_updates else
        'Updating when progress changes.' if active else 'No active work. Results stay still; use Refresh now to check again.')

    def workbench():
        repositories, analyses, incidents, imports = (snapshot[name] for name in ('repositories', 'analyses', 'incidents', 'imports'))
        names_by_id = {r['id']: r['full_name'] for r in repositories}
        def analysis_repo(item):
            return item.get('full_name') or names_by_id.get(item.get('repository_id'))
        names = list(dict.fromkeys([*(analysis_repo(a) for a in analyses),
            *(r['full_name'] for r in repositories), *(i['repo'] for i in incidents),
            *(j['url'] for j in imports)]))
        names = [name for name in names if name]
        active_repository = None
        if names:
            pending = st.session_state.get('pending_repository')
            if pending in names:
                st.session_state['active_repository'] = pending
                st.session_state.pop('pending_repository', None)
            if st.session_state.get('active_repository') not in names:
                st.session_state['active_repository'] = names[0]
            active_repository = st.selectbox('Repository', names, key='active_repository')
            st.caption('All four tabs below show only ' + active_repository + '.')
            repositories = [r for r in repositories if r['full_name'] == active_repository]
            analyses = [a for a in analyses if analysis_repo(a) == active_repository]
            incidents = [i for i in incidents if i['repo'] == active_repository]
            imports = [j for j in imports if j['url'].lower() == active_repository.lower()]
        tabs = st.tabs(['Repositories', 'Investigation', 'Repair comparison', 'Approval'])
        with tabs[0]:
            for item in imports[:5]:
                st.write(f"{'[Archived] ' if item.get('archived') else ''}Import {item['url']} · **{item['status']}** · {item.get('stage', '')}")
                if item['status'] in ('QUEUED', 'RUNNING') and st.button('Cancel request', key='cancel-' + item['id']):
                    call('POST', '/jobs/' + item['id'] + '/cancel')
                    st.rerun()
                if item['status'] not in ('QUEUED', 'RUNNING', 'CANCEL_REQUESTED'):
                    hidden = item.get('archived', False)
                    if st.button('Restore request' if hidden else 'Hide request', key='hide-import-' + item['id']):
                        call('PUT', '/jobs/' + item['id'] + '/archive', json={'archived': not hidden})
                        st.rerun()
                if item.get('error'):
                    st.warning(item['error'])
                    if st.button('Resume import', key='import-resume-' + item['id']):
                        call('POST', '/jobs/' + item['id'] + '/resume')
                        st.rerun()
            if repositories:
                repository = repositories[0]
                selected = repository['id']
                archived = repository.get('archived', False)
                if st.button('Restore repository' if archived else 'Hide repository and cancel its pending work', key='archive-repo-' + selected):
                    call('PUT', '/repository-connections/' + selected + '/archive', json={'archived': not archived})
                    st.rerun()
                if archived:
                    st.info('Archived history. Restoring visibility does not restart cancelled work or re-enable watching.')
                st.link_button('Open repository', repository['url'])
                st.write('Commit', repository['sha'], 'Languages', repository['languages'])
                st.json({'source_coverage': repository.get('coverage'), 'history_coverage': repository.get('history_coverage')})
                for plan in repository.get('plans', []):
                    st.write(f"{plan['path']} · {plan.get('language', 'unsupported')} · {plan.get('framework', '')} · **{plan['status']}**")
                    if plan.get('error'):
                        st.warning(plan['error'])
                    st.json({k: plan.get(k) for k in ('image', 'checks', 'warnings', 'verification_scope')})
                left, right = st.columns(2)
                if left.button('Analyse latest selected branch', key='analyse-' + selected, disabled=archived):
                    call('POST', '/analyses', json={'repository_id': selected})
                    st.rerun()
                if right.button('Stop watching' if repository.get('watch') else 'Watch failures and changes', key='watch-' + selected, disabled=archived):
                    call('PUT', '/repository-connections/' + selected + '/watch', json={'enabled': not repository.get('watch', False)})
                    st.rerun()
                if repository.get('watch_error'):
                    st.warning(repository['watch_error'])
                with st.expander('Investigate an existing GitHub report'):
                    report_type = st.radio('Report type', ['Issue', 'Failed workflow run'], key='report-type-' + selected)
                    report_number = st.number_input('Issue number' if report_type == 'Issue' else 'Workflow run ID', min_value=1, step=1, key='report-number-' + selected)
                    if st.button('Investigate report', key='report-' + selected):
                        body = {'repository_id': selected, 'issue_number' if report_type == 'Issue' else 'workflow_run_id': int(report_number)}
                        call('POST', '/analyses', json=body)
                        st.rerun()
                with st.expander('Repository inference preference'):
                    provider = st.selectbox('Model provider', ['ollama', 'groq', 'gemini'], index=['ollama', 'groq', 'gemini'].index(repository.get('model_provider') or 'ollama'), key='provider-' + selected)
                    cloud = st.checkbox('Allow this public repository to be processed by the selected free API provider', value=repository.get('cloud_allowed', False), key='cloud-' + selected)
                    if st.button('Save inference preference', key='inference-' + selected):
                        call('PUT', '/repository-connections/' + selected + '/inference', json={'provider': provider, 'cloud_allowed': cloud})
                        st.rerun()
            else:
                st.info('Paste a public GitHub URL above. Unsupported runtimes still receive source analysis and a coverage report.')
        with tabs[1]:
            if analyses:
                analysis_id = st.selectbox('Repository analysis', [a['id'] for a in analyses],
                    format_func=lambda value: next(f"{analysis_repo(a)} · {value[:8]}" for a in analyses if a['id'] == value),
                    key='analysis-' + active_repository)
                analysis = next(a for a in analyses if a['id'] == analysis_id)
                if analysis['status'] in ('QUEUED', 'RUNNING') and st.button('Cancel analysis', key='cancel-analysis-' + analysis_id):
                    call('POST', '/jobs/' + analysis_id + '/cancel')
                    st.rerun()
                if analysis['status'] not in ('QUEUED', 'RUNNING', 'CANCEL_REQUESTED'):
                    hidden = analysis.get('archived', False)
                    if st.button('Restore analysis' if hidden else 'Hide analysis', key='hide-analysis-' + analysis_id):
                        call('PUT', '/jobs/' + analysis_id + '/archive', json={'archived': not hidden})
                        st.rerun()
                st.write('Stage', analysis.get('stage', ''), 'Status', analysis['status'])
                if analysis.get('historical'):
                    st.info('Pinned reference analysis: evidence is restricted to that version and its historical cutoff.')
                if analysis.get('error'):
                    st.warning(analysis['error'])
                    if analysis['status'] == 'BLOCKED' and st.button('Resume analysis'):
                        call('POST', '/jobs/' + analysis_id + '/resume')
                        st.rerun()
                if analysis.get('summary'):
                    st.write(analysis['summary'])
                st.json({'result': analysis.get('result'), 'limitations': analysis.get('limitations', []), 'findings': analysis.get('findings', [])})
                with st.expander('Import, discovery and environment activity'):
                    timeline(events(analysis_id, 'analyses'), analysis['status'])
            if analyses and not incidents:
                st.info('This repository has analysis results only. No repair investigation was created, so there is no patch to compare or approve.')
            item = choose_incident(incidents, 'incident-timeline-' + str(active_repository))
            if item:
                incident_header(item, 'timeline')
                st.json(item.get('details', {}))
                if item.get('hypotheses'):
                    st.write('Competing hypotheses')
                    for hypothesis in item['hypotheses']['hypotheses']:
                        st.write(f"**{hypothesis['id']} · {hypothesis['status']}** — {hypothesis['explanation']}")
                        st.json({k: hypothesis[k] for k in ('supporting', 'contradicting', 'missing')})
                timeline(events(item['id']), item['status'])
        with tabs[2]:
            item = choose_incident(incidents, 'incident-comparison-' + str(active_repository))
            if item:
                incident_header(item, 'comparison')
                st.write('Shared frozen test bundle', item.get('test_bundle', {}))
                columns = st.columns(2)
                for column, author in zip(columns, ('A', 'B')):
                    with column:
                        st.write('Remediation Agent ' + author)
                        candidate = item.get('candidates', {}).get(author)
                        if candidate:
                            st.write('Revision', candidate['version'], 'Verified', candidate.get('verified', False), 'Eligible', candidate.get('eligible', False))
                            st.code(candidate.get('diff', ''), language='diff')
                            st.json(candidate.get('verification', {}))
                            st.json(candidate.get('review', {'error': candidate.get('error')}))
                        else:
                            st.caption('No candidate produced yet')
                if item.get('selection'):
                    st.write('Selection rationale')
                    st.json(item['selection'])
                    if item['selection'].get('converged'):
                        st.info('Both independent authors converged on one distinct repair. This is not evidence of two different solutions.')
        with tabs[3]:
            pending = [i for i in incidents if i.get('candidate')]
            item = choose_incident(pending, 'incident-approval-' + str(active_repository))
            if item:
                incident_header(item, 'approval')
                candidate = item['candidate']
                st.write(candidate['summary'])
                if item.get('hypotheses'):
                    st.write(item['hypotheses']['brief'])
                st.code(candidate['diff'], language='diff')
                st.json(candidate['verification'])
                st.write('Review', candidate['review']['explanation'])
                st.caption('Passing sandbox checks does not establish production recovery. Generated fixes are never automatically merged or deployed.')
                st.download_button('Download exact patch', candidate['diff'], file_name='repair.diff', key='download-' + item['id'])
                source = item.get('profile_snapshot', {}).get('source')
                if not source:
                    profiles = call('GET', '/repositories')
                    source = next((p['source'] for p in profiles if p['full_name'] == item['repo']), 'github')
                if source == 'github_public':
                    fork = github.get('login', '<connected account>') + '/' + item['repo'].split('/')[1]
                    st.write('Destination:', fork, '→ draft PR against', item['repo'])
                    st.write('Base:', candidate['base_sha'], 'Approved candidate:', candidate['hash'])
                if item['status'] == 'AWAITING_APPROVAL' and not item.get('archived'):
                    label = 'Approve exact patch and publish draft PR' if source in ('github', 'github_public') else 'Approve exact local patch'
                    approved = st.button(label, key='approve-' + item['id'], disabled=source == 'github_public' and not github.get('connected'))
                    rejected = st.button('Reject patch', key='reject-' + item['id'])
                    if approved or rejected:
                        call('POST', '/incidents/' + item['id'] + '/decision', json={'candidate_hash': candidate['hash'], 'base_sha': candidate['base_sha'], 'approved': approved})
                        st.rerun()
                elif item['status'] == 'PUBLICATION_BLOCKED' and not item.get('archived') and st.button('Retry approved publication', key='publish-retry-' + item['id']):
                    call('POST', '/incidents/' + item['id'] + '/retry')
                    st.rerun()
                if item.get('publication'):
                    if item['publication'].get('url'):
                        st.link_button('Open draft pull request', item['publication']['url'])
                    st.json(item['publication'])
    workbench()

    @st.fragment(run_every='2s' if live_updates and active else None)
    def poll_progress():
        # The timer itself renders nothing, so unchanged polls cannot dim the tabs.
        if live_updates and active:
            try:
                changed = load_snapshot(show_archived) != snapshot
            except httpx.HTTPError:
                st.warning('Progress connection interrupted. Use Refresh now to reconnect.')
                return
            if changed:
                st.rerun()

    poll_progress()
    with st.expander('Examples and connected local service monitoring'):
        st.caption('These controls use prepared examples. GitHub repository analysis above uses the repository you import.')
        language = st.selectbox('Example language', ['python', 'node'])
        faulty = st.checkbox('Prepare faulty example version', value=True)
        if st.button('Prepare managed example'):
            call('POST', '/managed-demos/' + language, json={'faulty': faulty})
            st.rerun()
        if st.button('Run quick example repair'):
            call('POST', '/demos/' + language)
            st.rerun()
        profiles = call('GET', '/repositories')
        deployable = [p['full_name'] for p in profiles if p.get('service_command') and p['enabled']]
        if deployable:
            name = st.selectbox('Approved service', deployable)
            if st.button('Start monitored service'):
                call('POST', '/deployments', json={'repo': name})
                st.rerun()
        for deployment in call('GET', '/deployments'):
            if deployment['active']:
                st.write(deployment.get('label', deployment['repo']), deployment['commit'])
                if deployment.get('url'):
                    st.link_button('Open service', deployment['url'])
                if deployment.get('error'):
                    st.warning(deployment['error'])
                if st.button('Stop monitoring', key='stop-' + deployment['id']):
                    call('POST', '/deployments/' + deployment['id'] + '/stop')
                    st.rerun()
except (httpx.HTTPError, ValueError) as exc:
    st.error(f'Local API request failed: {exc}')
