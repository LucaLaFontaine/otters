from unittest.mock import Mock

import pytest

from otters.drive import connectors


@pytest.fixture
def service(monkeypatch):
    # All network entry points are replaced, including the legacy fallback.
    get, post = Mock(), Mock()
    monkeypatch.setattr(connectors.requests, 'get', get)
    monkeypatch.setattr(connectors.requests, 'post', post)
    monkeypatch.setattr(connectors.requests, 'Session', Mock(side_effect=AssertionError('Unexpected fallback')))
    get.return_value.headers = {'Set-Cookie': 'test'}
    get.return_value.content = (b'<input name="ReturnUrl" value="/return">'
                                b'<input name="__RequestVerificationToken" value="test">')
    post.return_value.history = [Mock(headers={'Location': 'https://example.invalid/?code=test'})]
    post.return_value.status_code = 200
    post.return_value.json.return_value = {'access_token': 'test', 'refresh_token': 'test-refresh',
                                           'tables': [{'rows': [], 'columns': []}]}
    return get, post


CONFIG = {'api_url': 'https://example.invalid', 'dataset': '/original', 'client_id': 'analysis',
          'timezone': 'UTC', 'scope': 'report', 'tenant_url': 'https://tenant.invalid'}


@pytest.mark.parametrize('cls', [connectors.JoolConnector, connectors.JoolConnectorV2])
def test_explicit_settings_override_constructor_and_defaults(service, cls):
    get, post = service
    jool = cls(USER='sample', PASSWORD='test', root_url='https://identity.invalid',
               token_url='/custom', auth_url='/start', config=CONFIG)
    jool.get_reference_data('A', config={'dataset': '/readings', 'client_id': 'local'})
    calls = post.call_args_list
    assert calls[-1].args[0] == 'https://example.invalid/readings'
    assert calls[-2].kwargs['url'] == 'https://identity.invalid/custom'
    assert calls[-2].kwargs['data']['client_id'] == 'local'
    if cls is connectors.JoolConnector:
        assert get.call_args.args[0] == 'https://identity.invalid/start'
        assert get.call_args.kwargs['params']['client_id'] == 'local'
        assert calls[0].kwargs['data']['username'] == 'sample'
    else:
        assert calls[0].kwargs['data']['scope'] == 'report'
    assert jool.config['dataset'] == CONFIG['dataset']


def test_v2_cache_and_refresh_respect_client_settings(service):
    _, post = service
    jool = connectors.JoolConnectorV2(USER='sample', PASSWORD='test', root_url='https://identity.invalid',
                                      token_url='/custom', config=CONFIG)
    jool.get_reference_data('A')
    jool.get_reference_data('B')
    assert post.call_count == 3
    jool._token_expiry = None
    jool.get_reference_data('C')
    refresh = post.call_args_list[-2].kwargs
    assert refresh['url'] == 'https://identity.invalid/custom'
    assert refresh['data']['grant_type'] == 'refresh_token'
    assert refresh['data']['client_id'] == CONFIG['client_id']
    jool.get_reference_data('D', config={'client_id': 'other'})
    assert post.call_args_list[-2].kwargs['data']['client_id'] == 'other'
    assert post.call_args_list[-2].kwargs['data']['grant_type'] != 'refresh_token'


def test_constructor_options_take_precedence_without_exposing_settings(service):
    _, post = service
    config = dict(CONFIG, USER='configured', PASSWORD='configured', root_url='https://original.invalid')
    jool = connectors.JoolConnectorV2(USER='explicit', root_url='https://override.invalid', config=config)
    jool.get_reference_data('A')
    request = post.call_args_list[0].kwargs
    assert request['url'] == 'https://override.invalid/token'
    assert request['data']['username'] == 'explicit'
    assert 'USER' not in jool.config and 'PASSWORD' not in jool.config
    assert config['USER'] == 'configured'


@pytest.mark.parametrize('missing', ['cookie', 'form', 'redirect', 'result'])
def test_incomplete_legacy_responses_have_targeted_errors(service, missing):
    get, post = service
    if missing == 'cookie':
        get.return_value.headers = {}
    elif missing == 'form':
        get.return_value.content = b''
    elif missing == 'redirect':
        post.return_value.history = []
    else:
        post.return_value.json.return_value = {}
    jool = connectors.JoolConnector(USER='sample', PASSWORD='test', root_url='https://identity.invalid', config=CONFIG)
    with pytest.raises(RuntimeError, match='JOOL'):
        jool.get_bearer_auth()
