from unittest.mock import Mock

import pytest

from scripts.resume_deploy import Resume


@pytest.fixture
def resume(tmp_path, monkeypatch):
    monkeypatch.setenv('PROJECT_ID', 'transglobal-gcp-pr')
    monkeypatch.setenv('REGION', 'us-central1')
    state = tmp_path / '.state'
    state.mkdir()
    (state / 'manifest').write_text('transglobal-gcp-pr\nus-central1\n')
    (state / 'created').write_text('api\nfunction\ntopic\ndatabase\nsa:eventarc\nsa:gateway\n')
    return Resume(tmp_path)


def test_state_rejects_other_project(resume):
    (resume.state / 'manifest').write_text('other-project\nus-central1\n')
    with pytest.raises(RuntimeError, match='Manifiesto'):
        resume.check_state()


def test_failed_lookup_never_creates(resume):
    resume.gc = Mock(side_effect=RuntimeError('PERMISSION_DENIED'))
    with pytest.raises(RuntimeError):
        resume.ensure('gateway-api', 'academico-finanzas', ['list'], ['describe'], ['create'])
    resume.gc.assert_called_once_with('list')
    assert not (resume.state / 'pending').exists()


def test_existing_resource_is_reused_without_adopting(resume):
    resume.gc = Mock(side_effect=[[{'name': 'projects/p/academico-finanzas'}], {'name': 'academico-finanzas'}])
    resume.ensure('gateway-api', 'academico-finanzas', ['list'], ['describe'], ['create'])
    assert not resume.recorded('gateway-api')
    assert len(resume.gc.call_args_list) == 2


def test_pending_resource_reconciled_without_recreating(resume):
    (resume.state / 'pending').write_text('gateway-api\n')
    resume.gc = Mock(side_effect=[[{'name': 'projects/p/academico-finanzas'}], {'name': 'academico-finanzas'}])
    resume.ensure('gateway-api', 'academico-finanzas', ['list'], ['describe'], ['create'])
    assert resume.recorded('gateway-api')
    assert not (resume.state / 'pending').exists()
    assert len(resume.gc.call_args_list) == 2


def test_new_resource_preserves_manifest_and_records_success(resume):
    before = (resume.state / 'manifest').read_text()
    resume.gc = Mock(side_effect=[[], None, {'name': 'academico-finanzas'}])
    resume.ensure('gateway-api', 'academico-finanzas', ['list'], ['describe'], ['create'])
    assert resume.recorded('gateway-api')
    assert resume.recorded('api')
    assert (resume.state / 'manifest').read_text() == before
    assert not (resume.state / 'pending').exists()


def test_creation_failure_preserves_pending_for_next_attempt(resume):
    resume.gc = Mock(side_effect=[[], RuntimeError('serviceusage.services.use')])
    with pytest.raises(RuntimeError):
        resume.ensure('gateway-api', 'academico-finanzas', ['list'], ['describe'], ['create'])
    assert not resume.recorded('gateway-api')
    assert (resume.state / 'pending').read_text().strip() == 'gateway-api'


def test_incompatible_trigger_is_never_updated(resume):
    with pytest.raises(RuntimeError, match='no coincide'):
        resume.validate('trigger', {'destination': {'cloudRun': {'service': 'otro-servicio'}}})
