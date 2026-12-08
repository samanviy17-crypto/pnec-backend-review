"""Exercise administrator authorization and provider contracts with in-memory adapters."""
import base64

from app.routes import admin_publish


def test_authorized_editor_repository_operations(app, admin_client, monkeypatch):
    def no_provider(*args, **kwargs):
        raise AssertionError('Outbound provider calls are disabled')

    monkeypatch.setattr('requests.sessions.Session.request', no_provider)
    app.config.update(GITHUB_TOKEN='fixture', GROQ_API_KEY='fixture')
    path = 'pages/synthetic.html'
    unrelated = 'pages/untouched.html'
    upload_path = 'assets/images/synthetic.png'
    repository = {path: '<p>Original</p>\n', unrelated: 'Untouched'}
    snapshots = {(path, 'old-reference'): '<p>Archived</p>\n'}

    def get_file(path):
        return repository.get(path), 'fixture-file' if path in repository else None

    def get_file_at(path, ref):
        return snapshots.get((path, ref)), 'fixture-archive'

    def commit_single_file(path, new_content, **kwargs):
        if kwargs.get('expected_sha'):
            assert kwargs['expected_sha'] == 'fixture-file'
        repository[path] = new_content
        return {'commit_sha': 'fixture-commit'}

    def commit_multiple_files(files, **kwargs):
        repository.update((entry['path'], entry['content']) for entry in files)
        return {'commit_sha': 'fixture-commit', 'count': len(files)}

    monkeypatch.setattr(admin_publish.gh, 'repo_info', lambda: {'full_name': 'synthetic/site'})
    monkeypatch.setattr(admin_publish.gh, 'get_file', get_file)
    monkeypatch.setattr(admin_publish.gh, 'get_file_at', get_file_at)
    monkeypatch.setattr(admin_publish.gh, 'list_directory', lambda directory: [
        {'path': name} for name in repository if name.startswith(directory + '/')])
    monkeypatch.setattr(admin_publish.gh, 'file_history', lambda name, per_page: [
        {'sha': ref} for stored_path, ref in snapshots if stored_path == name][:per_page])
    monkeypatch.setattr(admin_publish.gh, 'workflow_runs', lambda per_page: [
        {'id': 10, 'status': 'completed', 'conclusion': 'success'}][:per_page])
    monkeypatch.setattr(admin_publish.gh, 'commit_single_file', commit_single_file)
    monkeypatch.setattr(admin_publish.gh, 'commit_multiple_files', commit_multiple_files)

    prefix = '/api/admin/publish'
    response = admin_client.get(f'{prefix}/health')
    assert response.status_code == 200 and response.json['github']['full_name'] == 'synthetic/site'
    response = admin_client.get(f'{prefix}/file', query_string={'path': path})
    assert response.status_code == 200 and response.json['content'] == repository[path]
    response = admin_client.get(f'{prefix}/pages')
    assert response.status_code == 200 and {page['path'] for page in response.json['pages']} == {path, unrelated}
    proposed = '<p>Edited</p>\n'
    response = admin_client.post(f'{prefix}/diff', json={'path': path, 'content': proposed})
    assert response.status_code == 200 and response.json['lines_added'] == response.json['lines_removed'] == 1
    assert repository[path] != proposed
    response = admin_client.post(f'{prefix}/file', json={
        'path': path, 'content': proposed, 'expected_sha': 'fixture-file'})
    assert response.status_code == 200 and repository[path] == proposed
    response = admin_client.post(f'{prefix}/files', json={'files': [
        {'path': path, 'content': 'Batch edited'}, {'path': 'pages/batch.html', 'content': 'Batch added'}]})
    assert response.status_code == 200 and response.json['count'] == 2
    assert repository[path] == 'Batch edited' and repository['pages/batch.html'] == 'Batch added'
    data = b'Synthetic upload'
    response = admin_client.post(f'{prefix}/upload', json={
        'path': upload_path, 'content_b64': base64.b64encode(data).decode('ascii')})
    assert response.status_code == 200 and repository[upload_path] == data
    response = admin_client.get(f'{prefix}/history', query_string={'path': path})
    assert response.status_code == 200 and response.json['items'] == [{'sha': 'old-reference'}]
    response = admin_client.get(f'{prefix}/file-at', query_string={'path': path, 'ref': 'old-reference'})
    assert response.status_code == 200 and response.json['content'] == snapshots[path, 'old-reference']
    response = admin_client.post(f'{prefix}/rollback', json={'path': path, 'sha': 'old-reference'})
    assert response.status_code == 200 and repository[path] == snapshots[path, 'old-reference']
    response = admin_client.get(f'{prefix}/status')
    assert response.status_code == 200 and response.json['items'][0]['conclusion'] == 'success'
    assert repository[unrelated] == 'Untouched'


def test_authorized_content_assistance_returns_offline_provider_results(app, admin_client, monkeypatch):
    import json
    from types import SimpleNamespace
    from app.models.page_template import PageTemplate

    def no_provider(*args, **kwargs):
        raise AssertionError('Outbound provider calls are disabled')

    monkeypatch.setattr('requests.sessions.Session.request', no_provider)
    app.config.update(GROQ_API_KEY='fixture')
    original = '<main><p>Synthetic source</p></main>'
    monkeypatch.setattr(admin_publish.gh, 'get_file', lambda path: (original, 'fixture-file'))
    section = {'type': 'hero', 'settings': {'headline': 'Synthetic headline'}}
    outputs = iter([
        '<section><h2>Synthetic section</h2></section>',
        f'Revise {admin_publish.PAGE_HTML_PLACEHOLDER}',
        '{"image_prompt":"synthetic building","alt":"Synthetic exterior"}',
        'Synthetic image description',
        json.dumps({'sections': [section]}),
        json.dumps(section),
    ])
    calls = []

    def respond(url, *, json, **kwargs):
        assert url.endswith('/chat/completions')
        calls.append(json['messages'][-1]['content'])
        output = next(outputs)
        return SimpleNamespace(status_code=200, ok=True, json=lambda: {
            'choices': [{'message': {'content': output}}], 'usage': {}})

    monkeypatch.setattr('requests.post', respond)
    rows = PageTemplate.query.count()
    cases = [
        ('/api/admin/ai/section', {'prompt': 'Synthetic section'}, 'html', '<section><h2>Synthetic section</h2></section>'),
        ('/api/admin/ai/prompt-engineer', {'path': 'pages/synthetic.html', 'description': 'Synthetic change'},
         'prompt', f'Revise {original}'),
        ('/api/cms/ai/placeholder-image', {'prompt': 'Synthetic image'}, 'alt', 'Synthetic exterior'),
        ('/api/cms/ai/alt-text', {'image_url': 'https://example.test/synthetic.png'}, 'alt', 'Synthetic image description'),
        ('/api/cms/ai/page', {'prompt': 'Synthetic page'}, 'sections', [section]),
        ('/api/cms/ai/section', {'prompt': 'Synthetic section'}, 'settings', section['settings']),
    ]
    for path, request, field, expected in cases:
        response = admin_client.post(path, json=request)
        assert response.status_code == 200, path
        assert response.json[field] == expected, path
    assert len(calls) == len(cases)
    assert PageTemplate.query.count() == rows
