"""Guided local CI presentation. All execution and merge gates live server-side."""
import httpx
import streamlit as st
from dotenv import load_dotenv

from src.repair.dashboard_client import call_api as call

load_dotenv()
calculator = st.session_state.get('workspace') == 'Calculator CI'
endpoint = '/calculator-demo' if calculator else '/ci-demo'
st.title('Calculator CI Demo' if calculator else 'Local CI Demo')
st.caption('Two developer roles · real code and Podman tests · optional AI repair · no GitHub pushes')
st.info('This is a controlled local demonstration. Developer A/B and PR cards represent roles. '
        'Git commits, test execution and agent calls are real. Merge protection is enforced by this app, not GitHub.')


def act(session, operation, **kwargs):
    call('POST', endpoint + '/' + session['id'] + '/actions', json={'operation': operation, **kwargs})
    st.rerun()


def test_result(result):
    if not result:
        return
    if result['passed']:
        st.success('Tests passed')
    else:
        st.error('Checks did not pass — merge blocked')
    st.caption('Source ' + result['sha'][:8] + ' · main ' + result['main_sha'][:8])
    with st.expander('Actual test command and output', expanded=not result['passed']):
        st.code(' '.join(result['command']), language='bash')
        st.code(result['output'], language='text')
        st.caption('Exit code: ' + str(result['code']))


try:
    session = call('GET', endpoint)
    if not session:
        st.write('A small calculator starts with addition, subtraction and division. Developer A adds multiplication. Developer B accidentally changes subtraction into addition.' if calculator else 'Start with a healthy checkout service. Developer A adds shipping support; Developer B introduces a tax-handling defect.')
        if st.button('Start demo', type='primary'):
            call('POST', endpoint)
            st.rerun()
        st.stop()

    job = session.get('job') or {}
    incident = session.get('incident') or {}
    busy = job.get('status') in ('QUEUED', 'RUNNING', 'CANCEL_REQUESTED')
    agent_busy = incident.get('status') in ('QUEUED', 'RUNNING', 'DECISION_QUEUED', 'APPROVED', 'CANCEL_REQUESTED')
    st.caption('Session ' + session['id'][:8] + ' · main ' + (session.get('main_sha') or 'preparing')[:8])
    st.write('**Start → Developer A → merge A → Developer B → failing tests → agents → approval → merge B**')
    left, right = st.columns([3, 1])
    if left.button('Refresh now'):
        st.rerun()
    if right.button('Reset demo'):
        call('POST', endpoint + '/reset')
        st.rerun()
    st.caption('Reset starts a new disposable session and keeps prior artifacts. Your repositories are untouched.')
    if busy:
        st.info('Working: ' + job.get('stage', job.get('operation', 'queued')) + ' · ' + job['status'])
    if job.get('error'):
        st.error(job['error'])
        if job.get('operation') in ('submit_A', 'submit_B', 'check_B', 'apply') and not busy and not agent_busy and st.button('Retry last local action'):
            act(session, job['operation'])
    if calculator:
        st.code('Expected: subtract(8, 3) == 5\nDeveloper B: return a + b  # returns 11\nRepair: return a - b', language='python')
    baseline = session.get('baseline')
    if not baseline or not baseline['passed']:
        st.subheader('Prepare and check baseline')
        st.write('The first run may build the trusted Python test image. Application checks run offline in Podman.')
        test_result(baseline)
        if not busy and st.button('Retry baseline setup'):
            act(session, 'initialize')
    else:
        st.success('Healthy baseline verified in Podman')
        a, b = session.get('contributions', {}).get('A'), session.get('contributions', {}).get('B')
        for author, item in [('A', a), ('B', b)]:
            with st.container(border=True):
                st.subheader('Developer ' + author)
                if author == 'B':
                    st.caption('Prepared educational defect: subtract(8, 3) returns 11 instead of 5.' if calculator else 'Prepared educational defect: removing the default tax rate breaks guest checkout.')
                if not item:
                    if st.button('Submit Developer ' + author + ' contribution', disabled=busy or agent_busy or (author == 'B' and (not a or a['status'] != 'MERGED'))):
                        act(session, 'submit_' + author)
                    continue
                st.write(item['title'] + ' · **' + item['status'] + '**')
                st.caption('Local branch: ' + item['branch'])
                with st.expander('View code changes'):
                    st.code(item['diff'], language='diff')
                test_result(item.get('check'))
                if item['status'] == 'MERGED':
                    st.success('Merged into local main')
                else:
                    if st.button('Merge Developer ' + author, disabled=busy or agent_busy or item['status'] != 'PASSED'):
                        act(session, 'merge_' + author)
                    if author == 'B' and st.button('Rerun Developer B checks', disabled=busy or agent_busy):
                        act(session, 'check_B')
        if b and b['status'] == 'FAILED' and not incident:
            st.subheader('Optional agent repair')
            providers = ['groq', 'ollama', 'gemini'] if calculator else ['ollama', 'groq', 'gemini']
            provider = st.selectbox('Repair model provider', providers)
            cloud = False
            if provider != 'ollama':
                cloud = st.checkbox('Allow the demo code to be sent to the selected API provider')
            if st.button('Investigate with agents', type='primary', disabled=busy or (provider != 'ollama' and not cloud)):
                act(session, 'investigate', provider=provider, cloud_allowed=cloud)
        if incident:
            st.subheader('Agent investigation')
            st.write('**' + incident['status'] + '** · ' + incident.get('stage', 'queued'))
            st.caption('Actual model requests: ' + str(incident.get('model_calls', 0)) + '/' + str(incident.get('model_call_limit', 64)))
            if incident.get('hypotheses'):
                with st.expander('Competing hypotheses'):
                    st.json(incident['hypotheses'])
            if incident.get('reason'):
                st.warning(incident['reason'])
            if incident.get('selection'):
                st.write('Selected repair: Author ' + incident['selection']['selected_author'])
                if incident['selection'].get('converged'):
                    st.caption('The independent authors converged on the same repair; they did not produce different solutions.')
            if incident['status'] in ('NEEDS_HUMAN', 'BLOCKED', 'STALE') and not busy and st.button('Retry agent investigation'):
                act(session, 'investigate', provider=session.get('model_provider', 'ollama'), cloud_allowed=session.get('cloud_allowed', False))
            for author, candidate in incident.get('candidates', {}).items():
                with st.expander('Repair Author ' + author + ' · ' + ('eligible' if candidate.get('eligible') else 'not eligible')):
                    st.code(candidate.get('diff', ''), language='diff')
                    st.json({k: candidate.get(k) for k in ('verification', 'review')})
            with st.expander('Agent timeline and tool results', expanded=agent_busy):
                turns = {}
                for event in session.get('agent_events', []):
                    body = event['body']
                    role = body.get('role') if isinstance(body, dict) else None
                    if role and event['kind'] in ('agent_started', 'agent_completed', 'agent_blocked'):
                        turns[role] = {'Agent': role, 'Status': event['kind'].removeprefix('agent_')}
                if turns:
                    st.dataframe(list(turns.values()), hide_index=True)
                for event in session.get('agent_events', []):
                    role = event['body'].get('role', '') if isinstance(event['body'], dict) else ''
                    with st.expander(str(event['seq']) + ' · ' + event['kind'] + ' ' + role):
                        st.json(event['body'])
            if incident.get('test_bundle'):
                with st.expander('Shared frozen test bundle'):
                    st.json(incident['test_bundle'])
            if incident.get('candidate') and incident['status'] in ('AWAITING_APPROVAL', 'PATCH_READY'):
                candidate = incident['candidate']
                st.subheader('Review the selected repair')
                st.write(candidate['summary'])
                st.code(candidate['diff'], language='diff')
                st.caption('Approval applies this exact repair locally. Merging into main remains a separate action.')
                applied = b and b.get('applied_hash') == candidate['hash']
                if applied:
                    st.success('Approved repair applied locally. Review the latest tests above, then merge Developer B.')
                elif st.button('Approve repair and retest' if incident['status'] == 'AWAITING_APPROVAL' else 'Apply approved repair and retest', disabled=busy):
                    act(session, 'apply', decision={'candidate_hash': candidate['hash'], 'base_sha': candidate['base_sha'], 'approved': True})
        if session['status'] == 'COMPLETED':
            st.success('Demo complete: both contributions are integrated and the final code passed the full test suite.')

    # Empty polling avoids dimming/redrawing the whole page when nothing changes.
    @st.fragment(run_every='2s' if busy or agent_busy else None)
    def poll():
        if (busy or agent_busy) and call('GET', endpoint) != session:
            st.rerun()
    poll()
except (httpx.HTTPError, ValueError) as exc:
    st.error(str(exc))
